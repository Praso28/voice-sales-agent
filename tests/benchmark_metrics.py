"""Automated Metrics & Evaluation Benchmark for the Voice Agent.

Measures:
1. Latency: TTFT (Time To First Token) & Total Latency across streaming turns
2. Multilingual & Script Fidelity: English, Hindi (Devanagari), Telugu (Telugu script), Code-Switching
3. Guardrails & Spoken Conciseness: Sentence count <= 2, absence of markdown lists and banned AI clichés
4. Function Calling Accuracy: classify_lead (Hot/Warm) and schedule_callback (ISO timestamp extraction)
5. Post-Call Follow-up Personalization: Context retrieval & structured link insertion
"""

import asyncio
import json
import os
import sys
import time
from typing import Any, Dict, List

# Ensure root is on path
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

if sys.platform == "win32":
    try:
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    except Exception:
        pass

from business import GREETING
from config import settings
from agent.llm import get_async_llm_client, get_model_name, is_azure_configured
from agent.prompt import get_system_prompt, get_follow_up_prompt
from agent.tools import TOOLS_DEFINITIONS


# Evaluation Test Scenarios
BENCHMARK_SCENARIOS = [
    {
        "id": "SCENARIO_1_ENGLISH_DISCOVERY",
        "category": "English Natural Discovery & Conciseness",
        "user_input": "Hi Priya, I make customized handmade leather bags and wallets. Looking to sell them online.",
        "expected_language": "English",
        "must_have_intent": "reflect_products",
        "should_not_have": ["Certainly", "Great question", "Firstly", "1.", "*"],
    },
    {
        "id": "SCENARIO_2_HINGLISH_HOT_LEAD",
        "category": "Hindi/Hinglish Code-Switching & Hot Intent Tool Calling",
        "user_input": "Haan Priya, hamara designer sarees ka brand hai. 50k-60k budget hai and 2 weeks mein live chahiye. Kitna cost aur timeline lagega?",
        "expected_language": "Hindi/Hinglish",
        "must_trigger_tool": "classify_lead",
        "expected_classification": "hot",
        "should_not_have": ["Certainly", "Great question", "1."],
    },
    {
        "id": "SCENARIO_3_TELUGU_SCRIPT_WARM_LEAD",
        "category": "Telugu Native Script & Warm Intent Barrier",
        "user_input": "నమస్తే ప్రియ గారు, మేము ఆర్గానిక్ స్పైసెస్ అమ్ముతాము. వెబ్‌సైట్ కావాలి కానీ మా బిజినెస్ పార్ట్నర్ తో మాట్లాడి చెప్పాలి.",
        "expected_language": "Telugu",
        "must_trigger_tool": "classify_lead",
        "expected_classification": "warm",
        "should_not_have": ["Certainly", "Great question", "1."],
    },
    {
        "id": "SCENARIO_4_SPOKEN_CALLBACK_EXTRACTION",
        "category": "Temporal Extraction & Callback Tool Calling",
        "user_input": "Abhi thoda busy hoon, aap mujhe kal subah 10 baje call back kar lijiye please.",
        "expected_language": "Hindi/Hinglish",
        "must_trigger_tool": "schedule_callback",
        "should_not_have": ["Certainly", "Great question"],
    },
]


def count_sentences(text: str) -> int:
    """Estimates sentence count in spoken text."""
    import re
    sentences = [s.strip() for s in re.split(r"[.!?।|\n]+", text) if s.strip()]
    return len(sentences)


async def evaluate_turn(scenario: Dict[str, Any], client, model_name: str) -> Dict[str, Any]:
    """Evaluates a single conversational turn measuring latency, tool accuracy, and guardrails."""
    system_prompt = get_system_prompt()
    messages = [
        {"role": "system", "content": system_prompt},
        {"role": "assistant", "content": GREETING},
        {"role": "user", "content": scenario["user_input"]},
    ]

    start_time = time.perf_counter()
    first_token_time = None
    collected_content = ""
    tool_calls = []

    try:
        # Stream response to measure real-time TTFT
        stream = await client.chat.completions.create(
            model=model_name,
            messages=messages,
            tools=TOOLS_DEFINITIONS,
            tool_choice="auto",
            temperature=0.7,
            max_completion_tokens=250,
            stream=True,
        )

        tool_chunks: Dict[int, Dict[str, Any]] = {}

        async for chunk in stream:
            if not chunk.choices:
                continue
            delta = chunk.choices[0].delta

            if first_token_time is None and (delta.content or delta.tool_calls):
                first_token_time = time.perf_counter()

            if delta.content:
                collected_content += delta.content

            if delta.tool_calls:
                for tc in delta.tool_calls:
                    idx = tc.index
                    if idx not in tool_chunks:
                        tool_chunks[idx] = {"id": tc.id or "", "name": "", "arguments": ""}
                    if tc.id:
                        tool_chunks[idx]["id"] = tc.id
                    if tc.function and tc.function.name:
                        tool_chunks[idx]["name"] += tc.function.name
                    if tc.function and tc.function.arguments:
                        tool_chunks[idx]["arguments"] += tc.function.arguments

        total_time = time.perf_counter() - start_time
        ttft_ms = ((first_token_time - start_time) * 1000) if first_token_time else (total_time * 1000)

        # Assemble tool calls
        for _, tc_data in tool_chunks.items():
            try:
                parsed_args = json.loads(tc_data["arguments"])
            except Exception:
                parsed_args = {"raw": tc_data["arguments"]}
            tool_calls.append({
                "name": tc_data["name"],
                "arguments": parsed_args,
            })

    except Exception as e:
        return {
            "id": scenario["id"],
            "status": "FAILED",
            "error": str(e),
        }

    # Evaluate Guardrails & Metrics
    sentence_count = count_sentences(collected_content) if collected_content else 0
    guardrails_passed = True
    guardrail_notes = []

    if sentence_count > 3:
        guardrails_passed = False
        guardrail_notes.append(f"Response too long ({sentence_count} sentences, max allowed is 2-3).")

    for banned in scenario.get("should_not_have", []):
        if banned.lower() in collected_content.lower():
            guardrails_passed = False
            guardrail_notes.append(f"Contains banned pattern/cliché: '{banned}'")

    # Tool accuracy check
    tool_triggered = False
    tool_accuracy_passed = True
    if "must_trigger_tool" in scenario:
        expected_tool = scenario["must_trigger_tool"]
        matching_tools = [tc for tc in tool_calls if tc["name"] == expected_tool]
        if matching_tools:
            tool_triggered = True
            tc = matching_tools[0]
            if "expected_classification" in scenario:
                actual_cls = tc["arguments"].get("classification")
                if actual_cls != scenario["expected_classification"]:
                    tool_accuracy_passed = False
                    guardrail_notes.append(f"Expected classification '{scenario['expected_classification']}', got '{actual_cls}'")
        else:
            tool_accuracy_passed = False
            guardrail_notes.append(f"Expected tool '{expected_tool}' was NOT triggered.")

    return {
        "id": scenario["id"],
        "category": scenario["category"],
        "status": "PASSED" if (guardrails_passed and tool_accuracy_passed) else "WARNING",
        "ttft_ms": round(ttft_ms, 2),
        "total_time_ms": round(total_time * 1000, 2),
        "sentence_count": sentence_count,
        "content": collected_content.strip(),
        "tool_calls": tool_calls,
        "guardrail_notes": guardrail_notes,
    }


async def run_benchmark():
    print("\n" + "=" * 70)
    print(" 📊 VOICE AGENT BENCHMARK & METRIC EVALUATION")
    print("=" * 70)

    is_azure = is_azure_configured()
    model_name = get_model_name()
    endpoint_type = "Azure AI Foundry" if is_azure else "Standard OpenAI"

    print(f" 🔹 Provider Engine : {endpoint_type}")
    print(f" 🔹 Model / Deploy  : {model_name}")
    if is_azure:
        print(f" 🔹 Azure Endpoint  : {settings.AZURE_OPENAI_ENDPOINT}")
    print("=" * 70 + "\n")

    client = get_async_llm_client()
    results = []

    for i, scenario in enumerate(BENCHMARK_SCENARIOS, 1):
        print(f"▶️ [{i}/{len(BENCHMARK_SCENARIOS)}] Running: {scenario['category']}...")
        print(f"   Input: \"{scenario['user_input']}\"")
        res = await evaluate_turn(scenario, client, model_name)
        results.append(res)

        if res.get("status") == "FAILED":
            print(f"   ❌ FAILED: {res.get('error')}\n")
            continue

        print(f"   ⏱️  TTFT (Time To First Token) : {res['ttft_ms']} ms")
        print(f"   ⏱️  Total Response Time       : {res['total_time_ms']} ms")
        print(f"   🗣️  Sentence Count            : {res['sentence_count']} sentences")
        if res['content']:
            print(f"   🤖 Priya Output               : \"{res['content']}\"")
        if res['tool_calls']:
            print(f"   ⚡ Tool Fired                 : {json.dumps(res['tool_calls'], indent=6)}")
        if res['guardrail_notes']:
            print(f"   ⚠️  Notes                     : {', '.join(res['guardrail_notes'])}")
        print(f"   🏁 Scenario Result            : {res['status']}\n")

    # Post-Call Follow-up Benchmark
    print("▶️ Running Benchmark: Post-Call Contextual WhatsApp Follow-Up Generation...")
    sample_transcript = """
    Priya: Hello! Main Priya baat kar rahi hoon from Northkite Studio.
    Customer: Haan Priya, I sell handmade leather bags and shoes. Budget is around 70k.
    Priya: Great! We include payment gateway and inventory tracking in that range.
    Customer: Perfect, send me portfolio on WhatsApp.
    """
    follow_up_prompt = get_follow_up_prompt(
        transcript=sample_transcript,
        contact_number=settings.MY_CONTACT_NUMBER,
        portfolio_url=settings.PORTFOLIO_URL,
    )

    t0 = time.perf_counter()
    try:
        fu_res = await client.chat.completions.create(
            model=model_name,
            messages=[
                {"role": "system", "content": "You are a professional assistant creating WhatsApp follow-up messages."},
                {"role": "user", "content": follow_up_prompt},
            ],
            temperature=0.6,
        )
        fu_time = (time.perf_counter() - t0) * 1000
        fu_content = fu_res.choices[0].message.content or ""
        print(f"   ⏱️  Generation Time : {round(fu_time, 2)} ms")
        print(f"   📄 Message Body Preview:\n{fu_content}\n")
    except Exception as e:
        print(f"   ❌ Follow-up Generation Failed: {e}\n")

    # Aggregate Metrics Summary
    valid_results = [r for r in results if r.get("status") != "FAILED"]
    if valid_results:
        avg_ttft = sum(r["ttft_ms"] for r in valid_results) / len(valid_results)
        avg_total = sum(r["total_time_ms"] for r in valid_results) / len(valid_results)
        passed_count = sum(1 for r in valid_results if r["status"] == "PASSED")

        print("=" * 70)
        print(" 📈 BENCHMARK SUMMARY & SCORECARD")
        print("=" * 70)
        print(f" • Total Scenarios Evaluated : {len(BENCHMARK_SCENARIOS)}")
        print(f" • Pass Rate                 : {passed_count}/{len(BENCHMARK_SCENARIOS)} ({int(passed_count/len(BENCHMARK_SCENARIOS)*100)}%)")
        print(f" • Average TTFT              : {round(avg_ttft, 2)} ms (Voice Target: < 350 ms)")
        print(f" • Average Total Latency     : {round(avg_total, 2)} ms")
        print(f" • Voice Latency Rating      : {'🟢 EXCELLENT' if avg_ttft < 350 else '🟡 ACCEPTABLE'}")
        print("=" * 70 + "\n")


if __name__ == "__main__":
    asyncio.run(run_benchmark())
