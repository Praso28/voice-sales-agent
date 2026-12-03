"""Dedicated Latency & TTFT Diagnostic Script for Azure AI Foundry.

Measures:
1. Cold Start vs. Warm Connection Pool TTFT
2. Token generation rate (tokens/sec)
3. Word-by-word streaming arrival for voice pipeline simulation
"""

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

from agent.llm import get_async_llm_client, get_model_name
from agent.prompt import get_system_prompt


async def test_single_turn_latency(client, model_name: str, turn_number: int, prompt: str):
    messages = [
        {"role": "system", "content": get_system_prompt()},
        {"role": "user", "content": prompt},
    ]

    start = time.perf_counter()
    first_token_time = None
    first_token_text = ""
    token_count = 0
    full_text = ""

    stream = await client.chat.completions.create(
        model=model_name,
        messages=messages,
        temperature=0.7,
        max_completion_tokens=150,
        stream=True,
    )

    async for chunk in stream:
        if not chunk.choices:
            continue
        delta = chunk.choices[0].delta
        if delta.content:
            if first_token_time is None:
                first_token_time = time.perf_counter()
                first_token_text = delta.content
            token_count += 1
            full_text += delta.content

    total_time = time.perf_counter() - start
    ttft_ms = ((first_token_time - start) * 1000) if first_token_time else (total_time * 1000)
    tok_per_sec = (token_count / (total_time - (first_token_time - start))) if (first_token_time and total_time > (first_token_time - start)) else 0

    print(f"🔹 Turn {turn_number} [Warm Connection]:")
    print(f"   ⏱️  TTFT (First Token Arrived) : {round(ttft_ms, 2)} ms")
    print(f"   ⏱️  Total Time for {token_count} tokens : {round(total_time * 1000, 2)} ms")
    print(f"   ⚡ Generation Speed          : {round(tok_per_sec, 2)} tokens/sec")
    print(f"   💬 First chunk received       : \"{first_token_text}\"")
    print(f"   🗣️  Full Spoken Output         : \"{full_text.strip()}\"\n")
    return ttft_ms


async def run_latency_diagnostic():
    print("\n" + "=" * 65)
    print(" ⏱️  AZURE AI FOUNDRY LATENCY & STREAMING DIAGNOSTIC")
    print("=" * 65)

    client = get_async_llm_client()
    model_name = get_model_name()
    print(f" Model Deployment: {model_name}\n")

    # Warm-up / Turn 1
    print("▶️ Turn 1 (Initial Handshake & TLS Warmup)...")
    await test_single_turn_latency(client, model_name, 1, "Hi Priya, I sell handmade sarees.")

    # Turn 2
    print("▶️ Turn 2 (Pooled Warm Connection)...")
    await test_single_turn_latency(client, model_name, 2, "What is the timeline to build a store?")

    # Turn 3
    print("▶️ Turn 3 (Multilingual Hinglish)...")
    await test_single_turn_latency(client, model_name, 3, "Humara budget 40k hai, payment gateway chahiye.")

    print("=" * 65)


if __name__ == "__main__":
    asyncio.run(run_latency_diagnostic())
