"""Interactive CLI REPL test harness for the voice agent.

Allows testing the full conversation loop, prompt dynamics, multilingual code-switching,
intent classification, mid-call WhatsApp actions, and post-call follow-ups locally
using only an OPENAI_API_KEY (no Vapi or Twilio account needed).
"""

import json
import os
import sys
import uuid

# Ensure root dir is on PYTHONPATH
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

if sys.platform == "win32":
    try:
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    except Exception:
        pass

from business import GREETING
from config import settings
from agent.prompt import get_system_prompt, get_follow_up_prompt
from agent.tools import TOOLS_DEFINITIONS, execute_tool_call_sync, get_or_create_session
from agent.llm import get_sync_llm_client, get_model_name, is_azure_configured
from services.whatsapp import send_whatsapp_message_sync


def run_repl():
    if not settings.OPENAI_API_KEY and not is_azure_configured():
        print("\n❌ Error: No LLM credentials configured.")
        print("Please set either OPENAI_API_KEY or (AZURE_OPENAI_API_KEY + AZURE_OPENAI_ENDPOINT) in your .env file.\n")
        return

    client = get_sync_llm_client()
    model_name = get_model_name()
    call_id = f"repl_test_{uuid.uuid4().hex[:8]}"
    phone_number = settings.PILOT_PHONE_NUMBER

    session = get_or_create_session(call_id, phone_number)

    print("\n" + "=" * 65)
    print(" 🎙️  VOICE AGENT — LOCAL CONVERSATION REPL")
    print("=" * 65)
    print(f" Session ID : {call_id}")
    print(f" Test Phone : {phone_number}")
    print(" Language   : Speak in English, Hindi, Telugu, or Hinglish/Teluglish")
    print(" Commands   : Type '/end' or '/quit' to finish call & generate WhatsApp follow-up")
    print("=" * 65 + "\n")

    system_prompt = get_system_prompt()
    messages = [
        {"role": "system", "content": system_prompt},
    ]

    # Priya's opening line
    initial_greeting = GREETING
    print(f"🤖 Priya: {initial_greeting}\n")
    messages.append({"role": "assistant", "content": initial_greeting})

    transcript_lines = [f"Priya: {initial_greeting}"]

    # Default to safe simulated WhatsApp dispatch in REPL
    if "DRY_RUN" not in os.environ:
        os.environ["DRY_RUN"] = "true"

    while True:
        try:
            user_input = input("👤 You: ").strip()
        except (KeyboardInterrupt, EOFError):
            print("\nExiting REPL...")
            break

        if not user_input:
            continue

        if user_input.lower() in ["/end", "/quit", "exit", "quit", "bye"]:
            print("\n📞 [CALL ENDED BY USER]\n")
            break

        transcript_lines.append(f"Customer: {user_input}")
        messages.append({"role": "user", "content": user_input})

        # Call LLM with tools
        try:
            response = client.chat.completions.create(
                model=model_name,
                messages=messages,
                tools=TOOLS_DEFINITIONS,
                tool_choice="auto",
                temperature=0.7,
                max_completion_tokens=250,
            )
        except Exception as e:
            print(f"\n❌ LLM API Error: {e}\n")
            continue

        choice = response.choices[0]
        response_msg = choice.message

        # Check if the model decided to execute tool(s)
        if response_msg.tool_calls:
            # Append the assistant message with tool calls to context
            messages.append(response_msg)

            for tool_call in response_msg.tool_calls:
                fn_name = tool_call.function.name
                fn_args = json.loads(tool_call.function.arguments)

                print(f"\n⚡ [TOOL FIRED: {fn_name}]")
                print(f"   Args: {json.dumps(fn_args, indent=2)}")

                # Execute handler synchronously in REPL
                result = execute_tool_call_sync(
                    name=fn_name,
                    args=fn_args,
                    call_id=call_id,
                    recipient_phone=phone_number,
                    dry_run=True,
                )
                print(f"   Result: {result.get('message')}\n")

                # Send tool execution output back to the model
                messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": tool_call.id,
                        "name": fn_name,
                        "content": json.dumps(result),
                    }
                )

            # Get follow-up assistant verbal response after tool execution
            second_response = client.chat.completions.create(
                model=model_name,
                messages=messages,
                temperature=0.7,
                max_completion_tokens=250,
            )
            assistant_reply = second_response.choices[0].message.content or ""
        else:
            assistant_reply = response_msg.content or ""

        if assistant_reply:
            print(f"🤖 Priya: {assistant_reply}\n")
            messages.append({"role": "assistant", "content": assistant_reply})
            transcript_lines.append(f"Priya: {assistant_reply}")

    # Generate Post-Call WhatsApp Follow-Up
    full_transcript = "\n".join(transcript_lines)
    session.transcript = full_transcript

    print("=" * 65)
    print(" 📋 POST-CALL PROCESSING & PERSONALIZED WHATSAPP GENERATION")
    print("=" * 65)

    follow_up_prompt = get_follow_up_prompt(
        transcript=full_transcript,
        contact_number=settings.MY_CONTACT_NUMBER,
        portfolio_url=settings.PORTFOLIO_URL,
    )

    try:
        follow_up_res = client.chat.completions.create(
            model=model_name,
            messages=[
                {"role": "system", "content": "You are a professional assistant creating WhatsApp follow-up messages."},
                {"role": "user", "content": follow_up_prompt},
            ],
            temperature=0.6,
        )
        final_whatsapp = follow_up_res.choices[0].message.content or ""
        print("\n✉️ Generated Follow-Up WhatsApp Body:")
        print("-" * 50)
        print(final_whatsapp)
        print("-" * 50)

        # Dispatch follow-up WhatsApp
        send_whatsapp_message_sync(to_number=phone_number, message_body=final_whatsapp, dry_run=True)
        session.whatsapp_post_call_sent = True

    except Exception as e:
        print(f"Error generating follow-up WhatsApp: {e}")

    print("\n✅ Pilot REPL test completed successfully.\n")


if __name__ == "__main__":
    run_repl()
