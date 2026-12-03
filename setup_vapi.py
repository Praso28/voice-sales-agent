"""Setup and synchronization script for Vapi Voice Assistant.

Configures:
- Deepgram Nova-3 multilingual STT (language=multi)
- GPT-4o with system prompt and function tools
- ElevenLabs Multilingual v2 TTS
- Sub-second barge-in, smart endpointing, backchanneling, and office background ambiance
- Server URL webhook for tool-calling & end-of-call reporting
"""

import os
import sys
import json
import requests

from business import AGENT_NAME, BUSINESS_NAME, GREETING
from config import settings
from agent.prompt import get_system_prompt
from agent.tools import TOOLS_DEFINITIONS


# Filled in by Vapi at call time, so the date never goes stale
VAPI_NOW = '{{"now" | date: "%A, %d %B %Y, %H:%M", "Asia/Kolkata"}}'


def setup_or_update_assistant(server_url: str = ""):
    api_key = settings.VAPI_API_KEY or os.environ.get("VAPI_API_KEY")
    if not api_key:
        print("\n❌ Error: VAPI_API_KEY is not configured.")
        print("Please add your VAPI_API_KEY to .env before running setup_vapi.py\n")
        return

    webhook_url = server_url or settings.SERVER_BASE_URL
    if not webhook_url:
        print("\n⚠️ Note: SERVER_BASE_URL is not set.")
        print("Webhook URL defaults to 'http://localhost:8000/vapi/webhook'.")
        print("For live calls, start ngrok (e.g. `ngrok http 8000`) and set SERVER_BASE_URL in .env!\n")
        webhook_url = "http://localhost:8000"

    if not webhook_url.endswith("/vapi/webhook"):
        webhook_endpoint = f"{webhook_url.rstrip('/')}/vapi/webhook"
    else:
        webhook_endpoint = webhook_url

    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }

    server = {"url": webhook_endpoint}
    if settings.VAPI_WEBHOOK_SECRET:
        server["secret"] = settings.VAPI_WEBHOOK_SECRET
    else:
        print("\n❌ Set VAPI_WEBHOOK_SECRET in .env first; the webhook rejects remote requests without it.\n")
        return

    # Format tools for Vapi with server URL attached
    vapi_tools = []
    for tool in TOOLS_DEFINITIONS:
        fn_data = tool["function"]
        vapi_tools.append({
            "async": False,
            "type": "function",
            "function": {
                "name": fn_data["name"],
                "description": fn_data["description"],
                "parameters": fn_data["parameters"],
            },
            "server": server,
        })

    if settings.AZURE_OPENAI_API_KEY and settings.AZURE_OPENAI_ENDPOINT:
        model_config = {
            "provider": "azure-openai",
            "model": settings.AZURE_OPENAI_DEPLOYMENT_NAME or "gpt-4o",
            "temperature": 0.7,
            "maxTokens": 250,
            "messages": [
                {
                    "role": "system",
                    "content": get_system_prompt(VAPI_NOW),
                }
            ],
            "tools": vapi_tools,
        }
    else:
        model_config = {
            "provider": "openai",
            "model": settings.OPENAI_MODEL_NAME or "gpt-4o",
            "temperature": 0.7,
            "maxTokens": 250,
            "messages": [
                {
                    "role": "system",
                    "content": get_system_prompt(VAPI_NOW),
                }
            ],
            "tools": vapi_tools,
        }

    assistant_payload = {
        "name": f"{BUSINESS_NAME} Voice Agent - {AGENT_NAME}",
        "firstMessage": GREETING,
        "transcriber": {
            "provider": "deepgram",
            "model": "nova-3",
            "language": "multi",
        },
        "model": model_config,
        "voice": {
            "provider": "11labs",
            "voiceId": settings.ELEVENLABS_VOICE_ID,
            "model": "eleven_multilingual_v2",
            "stability": 0.45,
            "similarityBoost": 0.8,
        },
        "startSpeakingPlan": {
            "waitSeconds": 0.4,
            "smartEndpointingEnabled": True,
        },
        "stopSpeakingPlan": {
            "numWords": 2,
            "voiceSeconds": 0.2,
            "backOffSeconds": 1.0,
        },
        "backgroundSound": "office",
        "backchannelingEnabled": True,
        "server": server,
        "serverMessages": [
            "end-of-call-report",
            "status-update",
            "tool-calls",
        ],
    }

    assistant_id = settings.VAPI_ASSISTANT_ID or os.environ.get("VAPI_ASSISTANT_ID")

    if assistant_id:
        # Update existing assistant
        print(f"🔄 Updating existing Vapi Assistant (ID: {assistant_id})...")
        url = f"https://api.vapi.ai/assistant/{assistant_id}"
        res = requests.patch(url, headers=headers, json=assistant_payload)
    else:
        # Create new assistant
        print("✨ Creating new Vapi Assistant...")
        url = "https://api.vapi.ai/assistant"
        res = requests.post(url, headers=headers, json=assistant_payload)

    if res.status_code in [200, 201]:
        data = res.json()
        new_id = data.get("id")
        print("\n✅ Vapi Assistant Configured Successfully!")
        print(f"🆔 Assistant ID: {new_id}")
        print(f"🔗 Webhook Server URL: {webhook_endpoint}")
        print("\n📌 Add this to your .env file:")
        print(f"VAPI_ASSISTANT_ID={new_id}\n")
    else:
        print(f"\n❌ Error from Vapi API ({res.status_code}): {res.text}\n")


if __name__ == "__main__":
    custom_url = sys.argv[1] if len(sys.argv) > 1 else ""
    setup_or_update_assistant(custom_url)
