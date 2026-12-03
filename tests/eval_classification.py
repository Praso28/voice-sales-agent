"""Scores hot / warm / cold classification on scripted conversations.

Calls the configured model (costs credits). Tools are never executed, so nothing
is sent or booked.
"""

import json
import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))
if sys.platform == "win32":
    sys.stdout.reconfigure(encoding="utf-8")

from agent.llm import get_model_name, get_sync_llm_client
from agent.prompt import get_system_prompt
from agent.tools import TOOLS_DEFINITIONS
from business import GREETING

CASES = [
    ("hot", ["I sell sarees. Budget is 70k and I want it live in two weeks. How soon can you start?"]),
    ("hot", ["Hamara jewellery brand hai, 80k budget ready hai. Details bhej dijiye, jaldi shuru karna hai."]),
    ("hot", ["We sell organic snacks and need payments and inventory next month. What will it cost? Send me the details."]),
    ("warm", ["I need a store for my furniture shop, but my brother handles these decisions. I have to ask him."]),
    ("warm", ["Website chahiye clothes ke liye, lekin abhi budget tight hai. Agle quarter mein dekhenge."]),
    ("warm", ["మాకు ఆన్‌లైన్ స్టోర్ కావాలి, కానీ మా పార్ట్‌నర్‌తో మాట్లాడి చెప్పాలి."]),
    ("cold", ["I'm just browsing. I don't have a business or any plans right now."]),
    ("cold", ["Bas dekh rahe hain, kuch lena nahi hai abhi. Details share nahi karna."]),
    ("cold", ["Not interested, I only picked up out of curiosity."]),
]
NUDGE = "That's all I can tell you for now. I have to go."


def classify(client, turns):
    """Plays the customer turns and returns the first classification made, or None."""
    messages = [{"role": "system", "content": get_system_prompt()}, {"role": "assistant", "content": GREETING}]
    for turn in [*turns, NUDGE]:
        messages.append({"role": "user", "content": turn})
        reply = client.chat.completions.create(
            model=get_model_name(), messages=messages, tools=TOOLS_DEFINITIONS, temperature=0
        ).choices[0].message
        for call in reply.tool_calls or []:
            if call.function.name == "classify_lead":
                return json.loads(call.function.arguments).get("classification")
        messages.append({"role": "assistant", "content": reply.content or "Okay, noted."})
    return None


def main():
    client = get_sync_llm_client()
    correct = 0
    for expected, turns in CASES:
        got = classify(client, turns)
        correct += got == expected
        print(f"{'PASS' if got == expected else 'FAIL'}  expected {expected:<4}  got {got or 'none':<4}  {turns[0][:60]}")
    print(f"\n{correct}/{len(CASES)} classified as expected with {get_model_name()}")


if __name__ == "__main__":
    main()
