"""Scores hot / warm / cold classification on scripted conversations.

Calls the configured model (costs credits) through the simulator's lead scorer.
Tools are never executed, so nothing is sent or booked. The phone path (Vapi)
classifies inside the conversation model and is not covered.
"""

import asyncio
import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))
if sys.platform == "win32":
    sys.stdout.reconfigure(encoding="utf-8")

from agent.classifier import classify
from agent.llm import get_async_llm_client, get_model_name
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
async def score(turns):
    """Scores the customer turns the way the browser simulator does."""
    history = [{"role": "assistant", "content": GREETING}]
    history += [{"role": "user", "content": turn} for turn in turns]
    lead = await classify(get_async_llm_client(), history)
    return lead and lead.get("classification")


async def main():
    correct = 0
    for expected, turns in CASES:
        got = await score(turns)
        correct += got == expected
        print(f"{'PASS' if got == expected else 'FAIL'}  expected {expected:<4}  got {got or 'none':<4}  {turns[0][:60]}")
    print(f"\n{correct}/{len(CASES)} classified as expected with {get_model_name()}")


if __name__ == "__main__":
    asyncio.run(main())
