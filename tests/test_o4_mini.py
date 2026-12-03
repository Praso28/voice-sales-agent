"""Test o4-mini deployment streaming latency and tool calling on Azure Foundry."""

import asyncio
import os
import sys
import time

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

if sys.platform == "win32":
    try:
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    except Exception:
        pass

from agent.llm import get_async_llm_client
from agent.prompt import get_system_prompt
from agent.tools import TOOLS_DEFINITIONS


async def test_o4_mini():
    client = get_async_llm_client()
    deployment = "o4-mini"

    print(f"\n🚀 Testing deployment: {deployment} on Azure AI Foundry...")

    messages = [
        {"role": "system", "content": get_system_prompt()},
        {"role": "user", "content": "Hi Priya, I sell designer sarees with a 50k budget. Need it live in 2 weeks."},
    ]

    start = time.perf_counter()
    first_token_time = None
    collected_text = ""
    tool_calls = []

    try:
        res = await client.chat.completions.create(
            model=deployment,
            messages=messages,
            tools=TOOLS_DEFINITIONS,
            tool_choice="auto",
        )
        total_time = (time.perf_counter() - start) * 1000
        msg = res.choices[0].message

        print(f"⏱️ Total Response Latency : {round(total_time, 2)} ms")
        if msg.tool_calls:
            print(f"⚡ Tool Called: {msg.tool_calls[0].function.name}")
            print(f"   Args: {msg.tool_calls[0].function.arguments}")
        if msg.content:
            print(f"🤖 Output: {msg.content}")

    except Exception as e:
        print(f"❌ Error with {deployment}: {e}")


if __name__ == "__main__":
    asyncio.run(test_o4_mini())
