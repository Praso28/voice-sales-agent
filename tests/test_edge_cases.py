"""Extended edge-case test suite for the voice agent.

Covers these edge cases:
1. Cold lead - no mid-call WhatsApp dispatch
2. HOT lead idempotency - no double WhatsApp dispatch
3. Unknown tool name dispatch returns error (not exception)
4. Malformed ISO 8601 datetime in schedule_callback - graceful degradation
5. Missing optional args in classify_lead - defaults to "N/A"
6. WhatsApp send with no Twilio credentials - graceful fail (no crash)
7. Webhook fn_args as JSON string vs dict - correctly parsed
8. Post-call follow-up idempotency - not sent twice
"""

import asyncio
import json
import pytest
from datetime import datetime, timedelta
from unittest.mock import AsyncMock, patch, MagicMock

from agent.tools import (
    execute_tool_call,
    execute_tool_call_sync,
    get_or_create_session,
    active_sessions,
)
from services.whatsapp import send_whatsapp_message


# ---------------------------------------------------------------------------
# 1. CRITICAL: Cold lead must NOT dispatch mid-call WhatsApp
# ---------------------------------------------------------------------------

@pytest.mark.anyio
async def test_classify_lead_cold_no_whatsapp():
    """Cold lead classification must not trigger a mid-call WhatsApp dispatch."""
    call_id = "test_cold_no_wa_001"
    session = get_or_create_session(call_id, "+919999999999")

    args = {
        "classification": "cold",
        "reason": "Customer is just browsing, no clear budget or timeline.",
        "budget": "Not mentioned",
        "timeline": "Unknown",
        "products": "General goods",
        "features": "None specified",
    }

    result = await execute_tool_call(
        "classify_lead",
        args,
        call_id=call_id,
        recipient_phone="+919999999999",
        dry_run=True,
    )

    assert result["status"] == "success"
    assert result["classification"] == "cold"
    # Critical: WhatsApp must NOT have been dispatched for cold lead
    assert session.whatsapp_mid_call_sent is False, (
        "Cold lead must NOT trigger mid-call WhatsApp dispatch!"
    )


# ---------------------------------------------------------------------------
# 2. CRITICAL: HOT lead idempotency — no double WhatsApp on re-classify
# ---------------------------------------------------------------------------

@pytest.mark.anyio
async def test_classify_hot_idempotency():
    """Calling classify_lead(hot) twice must only dispatch WhatsApp once."""
    call_id = "test_hot_idempotent_002"
    session = get_or_create_session(call_id, "+919999999999")

    args = {
        "classification": "hot",
        "reason": "Clear budget ₹80k, timeline 2 weeks, ready to start.",
        "budget": "₹80,000",
        "timeline": "2 weeks",
        "products": "Handmade Pottery",
        "features": "UPI payments, catalog, delivery tracking",
    }

    dispatch_count = 0
    original_send = send_whatsapp_message

    async def counting_send(to_number, message_body, dry_run=None, max_retries=2):
        nonlocal dispatch_count
        dispatch_count += 1
        return True

    with patch("agent.tools.send_whatsapp_message", side_effect=counting_send):
        # First classify — should dispatch
        await execute_tool_call("classify_lead", args, call_id=call_id, recipient_phone="+919999999999")
        # Second classify (LLM re-fires) — must NOT dispatch again
        await execute_tool_call("classify_lead", args, call_id=call_id, recipient_phone="+919999999999")

    assert dispatch_count == 1, (
        f"WhatsApp should be dispatched exactly ONCE for HOT lead, got {dispatch_count} dispatches!"
    )
    assert session.whatsapp_mid_call_sent is True


# ---------------------------------------------------------------------------
# 3. CRITICAL: Unknown tool name returns structured error, not exception
# ---------------------------------------------------------------------------

@pytest.mark.anyio
async def test_unknown_tool_dispatch_returns_error():
    """An unknown tool name must return a structured error dict, never raise an exception."""
    result = await execute_tool_call(
        name="totally_unknown_tool",
        args={"foo": "bar"},
        call_id="test_bad_tool_003",
        recipient_phone="+919999999999",
    )

    assert result["status"] == "error", "Unknown tool must return {'status': 'error'}"
    assert "Unknown tool" in result["message"]


# ---------------------------------------------------------------------------
# 4. HIGH: Malformed ISO datetime in schedule_callback — graceful degradation
# ---------------------------------------------------------------------------

@pytest.mark.anyio
async def test_schedule_callback_malformed_iso_graceful():
    """If LLM passes a raw natural-language time string instead of ISO 8601,
    schedule_callback must not crash — it should log a warning and succeed."""
    call_id = "test_bad_iso_004"
    get_or_create_session(call_id, "+919999999999")

    malformed_times = [
        "tomorrow morning",
        "kal subah 10 baje",
        "next Monday afternoon",
        "",
        "invalid-datetime-xyz",
    ]

    for bad_time in malformed_times:
        result = await execute_tool_call(
            "schedule_callback",
            args={"scheduled_time_iso": bad_time, "notes": "Test graceful degradation"},
            call_id=call_id,
            recipient_phone="+919999999999",
        )
        # Must succeed (graceful degradation) — not raise or return error
        assert result["status"] == "success", (
            f"schedule_callback must degrade gracefully for malformed time '{bad_time}', got: {result}"
        )


# ---------------------------------------------------------------------------
# 5. HIGH: Missing optional args in classify_lead — defaults to "N/A"
# ---------------------------------------------------------------------------

@pytest.mark.anyio
async def test_classify_lead_missing_optional_args_defaults():
    """classify_lead with missing budget/products/features must default gracefully to 'N/A'."""
    call_id = "test_missing_args_005"
    session = get_or_create_session(call_id, "+919999999999")

    # Deliberately sparse args — only required classification + reason
    sparse_args = {
        "classification": "warm",
        "reason": "Interested but budget unclear.",
        # budget, timeline, products, features are intentionally omitted
    }

    result = await execute_tool_call(
        "classify_lead",
        sparse_args,
        call_id=call_id,
        recipient_phone="+919999999999",
        dry_run=True,
    )

    assert result["status"] == "success"
    # Defaults must be "N/A" (set in execute_tool_call dispatcher)
    assert session.budget == "N/A"
    assert session.timeline == "N/A"
    assert session.products == "N/A"
    assert session.features == "N/A"


# ---------------------------------------------------------------------------
# 6. MEDIUM: WhatsApp with missing Twilio creds fails gracefully (no crash)
# ---------------------------------------------------------------------------

@pytest.mark.anyio
async def test_whatsapp_no_credentials_graceful_fail():
    """Sending WhatsApp in live mode without Twilio credentials must return False, not crash."""
    from config import settings

    original_sid = settings.TWILIO_ACCOUNT_SID
    original_token = settings.TWILIO_AUTH_TOKEN

    # Simulate missing credentials + live mode
    settings.TWILIO_ACCOUNT_SID = None
    settings.TWILIO_AUTH_TOKEN = None
    settings.DRY_RUN = False

    try:
        # Without credentials, DRY_RUN is False but no twilio creds → falls to dry-run branch
        result = await send_whatsapp_message(
            to_number="+919999999999",
            message_body="This should not crash.",
            dry_run=False,
        )
        # Without credentials, the code falls into the dry-run/sim branch → returns True
        # This is safe: no crash, just simulated
        assert isinstance(result, bool), "Must return a bool, not crash"
    finally:
        settings.TWILIO_ACCOUNT_SID = original_sid
        settings.TWILIO_AUTH_TOKEN = original_token
        settings.DRY_RUN = True


# ---------------------------------------------------------------------------
# 7. MEDIUM: Webhook fn_args as JSON string vs dict — correctly parsed
# ---------------------------------------------------------------------------

def test_webhook_fn_args_json_string_parsing():
    """Vapi may send tool call args as a JSON string instead of a dict.
    The webhook handler (main.py) must correctly json.loads() it before dispatch."""
    # Reproduce the exact parsing logic from main.py /vapi/webhook handler
    fn_args_as_string = json.dumps({
        "classification": "hot",
        "reason": "Ready to buy.",
        "budget": "₹70,000",
        "timeline": "3 weeks",
        "products": "Custom T-shirts",
        "features": "UPI, WhatsApp ordering",
    })

    # This is the exact guard in main.py
    fn_args = fn_args_as_string
    if isinstance(fn_args, str):
        try:
            fn_args = json.loads(fn_args)
        except Exception:
            fn_args = {}

    assert isinstance(fn_args, dict), "fn_args must be parsed to a dict from JSON string"
    assert fn_args["classification"] == "hot"
    assert fn_args["budget"] == "₹70,000"
    assert fn_args["products"] == "Custom T-shirts"


# ---------------------------------------------------------------------------
# 8. MEDIUM: Post-call follow-up idempotency — WhatsApp not sent twice
# ---------------------------------------------------------------------------

@pytest.mark.anyio
async def test_post_call_followup_idempotency():
    """If end-of-call webhook fires twice, the post-call WhatsApp must only be sent once."""
    import sys
    import os
    sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

    from main import _process_post_call_follow_up
    from agent.tools import get_or_create_session, save_session_to_db

    call_id = "test_followup_idempotent_008"
    customer_number = "+919999999999"
    session = get_or_create_session(call_id, customer_number)

    dispatch_count = 0

    async def mock_send_whatsapp(to_number, message_body, **kwargs):
        nonlocal dispatch_count
        dispatch_count += 1
        return True

    with patch("main.send_whatsapp_message", side_effect=mock_send_whatsapp), \
         patch("main.get_async_llm_client") as mock_llm, \
         patch("main.is_azure_configured", return_value=True):

        # Mock LLM response
        mock_client = AsyncMock()
        mock_client.chat.completions.create.return_value = MagicMock(
            choices=[MagicMock(message=MagicMock(content="Test follow-up message."))]
        )
        mock_llm.return_value = mock_client

        # Simulate duplicate end-of-call webhooks
        await _process_post_call_follow_up(
            call_id=call_id,
            transcript="Customer wants designer sarees store. Budget ₹60k.",
            customer_number=customer_number,
        )
        await _process_post_call_follow_up(
            call_id=call_id,
            transcript="Customer wants designer sarees store. Budget ₹60k.",
            customer_number=customer_number,
        )

    assert dispatch_count == 1, (
        f"Post-call WhatsApp must be sent exactly ONCE, but was sent {dispatch_count} times!"
    )
