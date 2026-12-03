"""Lead scoring for the browser simulator, run alongside the spoken reply.

Asking the reply model to call classify_lead first meant two model calls before
the caller heard anything. This is a separate request that runs in parallel.
"""

import json
import re
from typing import Any, Dict, List, Optional

from agent.llm import get_model_name
from agent.tools import TOOLS_DEFINITIONS

CLASSIFY_TOOL = next(t for t in TOOLS_DEFINITIONS if t["function"]["name"] == "classify_lead")

# Everything except classification, for the model that writes the reply
REPLY_TOOLS = [t for t in TOOLS_DEFINITIONS if t is not CLASSIFY_TOOL]

REPLY_NOTE = (
    "FOR THIS CALL: another system scores the lead and sends the WhatsApp overview. "
    "Ignore the instructions above about classify_lead, and do not say that you are sending anything; "
    "the system announces that itself. "
    "Call schedule_callback ONLY if the customer's latest message asks to be called back or says when to talk again. "
    "A launch date, deadline or timeline is not a callback time. Never book or mention a call they did not ask for. "
    "Do not mention WhatsApp unless the customer asks about it."
)

RUBRIC = """Score the buying intent of the customer in this sales call, using the whole conversation.
hot: asks about cost or delivery or details with real intent, has a clear budget (about 50k rupees or more), or wants to launch within 1-2 months.
warm: has a genuine need but names a hurdle (tight budget, partner or family decides, next quarter).
cold: just browsing, no clear product or timeline, or will not share details.
Fill unknown fields with "Unknown". Write every field in English, about the customer in the third person."""


async def classify(client, history: List[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """Returns the classify_lead arguments for the conversation so far."""
    transcript = "\n".join(
        f"{'Customer' if m['role'] == 'user' else 'Agent'}: {m['content']}"
        for m in history
        if m["role"] in ("user", "assistant") and m.get("content")
    )
    response = await client.chat.completions.create(
        model=get_model_name(),
        messages=[{"role": "system", "content": RUBRIC}, {"role": "user", "content": transcript}],
        tools=[CLASSIFY_TOOL],
        tool_choice={"type": "function", "function": {"name": "classify_lead"}},
        temperature=0,
        max_completion_tokens=250,
    )
    calls = response.choices[0].message.tool_calls
    return json.loads(calls[0].function.arguments) if calls else None


# The model booked calls nobody asked for despite being told not to, so the callback
# tool is only offered when the caller's words point to calling or talking later
CALLBACK_CUES = re.compile(
    r"\b(call|callback|ring|later|tomorrow|tonight|driving|busy|kal|parso|baad|baje|repu|tarvata"
    r"|(mon|tues|wednes|thurs|fri|satur|sun)day|next week|o'?clock|\d{1,2}(:\d\d)?\s*[ap]\.?m\b)"
    r"|कॉल|कल|बाद|बजे|కాల్|రేపు|తర్వాత|గంట",
    re.IGNORECASE,
)


def reply_tools(message: str) -> Dict[str, Any]:
    """Tool arguments for the reply request, based on the caller's latest message."""
    return {"tools": REPLY_TOOLS, "tool_choice": "auto"} if CALLBACK_CUES.search(message) else {}


# Spoken once, when the overview goes out
ANNOUNCEMENTS = {
    "telugu": "మా వివరాలను ఇప్పుడే మీ వాట్సాప్‌కి పంపుతున్నాను.",
    "hindi": "मैं अभी आपके WhatsApp पर हमारी details भेज रही हूँ।",
    "english": "I'm sending our overview to your WhatsApp now.",
}
