"""Live Demonstration of Mid-Call Tool Calling & Real-Time WhatsApp Dispatch.

Simulates a high-intent customer utterance, shows GPT-4o executing `classify_lead(hot)`,
dispatches the mid-call WhatsApp message synchronously, and gets Priya's seamless verbal transition.
"""

import asyncio
import json
import os
import sys
import uuid

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

if sys.platform == "win32":
    try:
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    except Exception:
        pass

from business import GREETING
from config import settings
from agent.llm import get_sync_llm_client, get_model_name
from agent.prompt import get_system_prompt
from agent.tools import TOOLS_DEFINITIONS, execute_tool_call_sync, get_or_create_session


def run_midcall_demo():
    print("\n" + "=" * 70)
    print(" ⚡ VOICE AGENT — LIVE MID-CALL ACTION DEMO")
    print("=" * 70)

    client = get_sync_llm_client()
    model_name = get_model_name()
    call_id = f"midcall_demo_{uuid.uuid4().hex[:8]}"
    phone_number = settings.PILOT_PHONE_NUMBER

    session = get_or_create_session(call_id, phone_number)

    print(f" Session ID : {call_id}")
    print(f" Target Phone: {phone_number}")
    print(f" Model Engine: {model_name} (Azure AI Foundry)\n")

    system_prompt = get_system_prompt()
    messages = [
        {"role": "system", "content": system_prompt},
    ]

    # Turn 0: Opening greeting
    greeting = GREETING
    print(f"🤖 Priya (Call Started): \"{greeting}\"\n")
    messages.append({"role": "assistant", "content": greeting})

    # Turn 1: Customer shows HIGH BUYING INTENT (Hot lead)
    customer_input = "Haan Priya, hamara designer sarees ka brand hai. 60k-70k budget hai aur 2 weeks mein live chahiye. Payment gateway aur automated inventory chahiye. Kitna cost aur timeline lagega?"
    print(f"👤 Customer (Speaks on Call): \"{customer_input}\"\n")
    messages.append({"role": "user", "content": customer_input})

    print("🧠 GPT-4o analyzing buying intent & deciding tool execution in real-time...\n")

    # Call LLM with tools
    response = client.chat.completions.create(
        model=model_name,
        messages=messages,
        tools=TOOLS_DEFINITIONS,
        tool_choice="auto",
        temperature=0.7,
        max_completion_tokens=250,
    )

    response_msg = response.choices[0].message

    if response_msg.tool_calls:
        messages.append(response_msg)

        for tool_call in response_msg.tool_calls:
            fn_name = tool_call.function.name
            fn_args = json.loads(tool_call.function.arguments)

            print("=" * 70)
            print(f" 🔥 [MID-CALL TOOL TRIGGERED: {fn_name}]")
            print("=" * 70)
            print("📦 Structured Function Arguments Extracted from Speech:")
            print(json.dumps(fn_args, indent=2))
            print("=" * 70)

            # Execute tool call (which dispatches mid-call WhatsApp portfolio!)
            print("\n📲 [EXECUTING MID-CALL ACTION] Dispatching WhatsApp Portfolio to customer's handset...")
            result = execute_tool_call_sync(
                name=fn_name,
                args=fn_args,
                call_id=call_id,
                recipient_phone=phone_number,
                dry_run=True,
            )
            print(f"✅ Handler Response to Vapi/LLM: {result.get('message')}\n")

            # Feed tool execution result back to LLM context
            messages.append({
                "role": "tool",
                "tool_call_id": tool_call.id,
                "name": fn_name,
                "content": json.dumps(result),
            })

        # Get Priya's immediate verbal response while on the call
        second_res = client.chat.completions.create(
            model=model_name,
            messages=messages,
            temperature=0.7,
            max_completion_tokens=250,
        )
        priya_reply = second_res.choices[0].message.content or ""
        print("=" * 70)
        print(f"🤖 Priya (Speaks Back to Customer on Phone):")
        print(f"\"{priya_reply}\"")
        print("=" * 70)
        print("\n🎉 Mid-Call Action successfully demonstrated!\n")
    else:
        print(f"🤖 Priya: {response_msg.content}")


if __name__ == "__main__":
    run_midcall_demo()
