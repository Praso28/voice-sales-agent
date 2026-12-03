"""Tests for the voice agent components."""

import pytest
import asyncio
from datetime import datetime, timedelta
from agent.prompt import get_system_prompt, get_follow_up_prompt
from agent.tools import (
    execute_tool_call,
    execute_tool_call_sync,
    get_or_create_session,
    save_session_to_db,
    load_session_from_db,
    active_sessions,
)
from services.whatsapp import send_whatsapp_message, send_whatsapp_message_sync
from config import settings


def test_system_prompt_structure():
    prompt = get_system_prompt()
    assert "Priya" in prompt
    assert "Northkite Studio" in prompt
    assert "ARTICLE 1: COMPANY IDENTITY & VALUE PROPOSITION" in prompt
    assert "ARTICLE 2: VOICE & SPOKEN CONVERSATIONAL DYNAMICS" in prompt
    assert "ARTICLE 3: LANGUAGE & CODE-SWITCHING POLICY" in prompt
    assert "ARTICLE 5: INTENT CLASSIFICATION & ACTION PLAYBOOK" in prompt
    assert "ARTICLE 6: OBJECTION HANDLING PLAYBOOK" in prompt


@pytest.mark.anyio
async def test_classify_lead_hot_async():
    call_id = "test_hot_call_001"
    session = get_or_create_session(call_id, "+919999999999")
    
    args = {
        "classification": "hot",
        "reason": "Customer is ready with 80k budget and wants store live in 2 weeks",
        "budget": "₹80,000",
        "timeline": "2 weeks",
        "products": "Handcrafted Leather Bags",
        "features": "UPI payments, inventory sync, mobile checkout",
    }
    
    result = await execute_tool_call(
        "classify_lead",
        args,
        call_id=call_id,
        recipient_phone="+919999999999",
        dry_run=True,
    )
    
    assert result["status"] == "success"
    assert result["classification"] == "hot"
    assert session.classification == "hot"
    assert session.products == "Handcrafted Leather Bags"
    assert session.whatsapp_mid_call_sent is True


@pytest.mark.anyio
async def test_classify_lead_warm_async():
    call_id = "test_warm_call_002"
    session = get_or_create_session(call_id, "+919999999999")
    
    args = {
        "classification": "warm",
        "reason": "Needs to discuss with business partner before deciding budget",
        "budget": "Approx ₹40,000",
        "timeline": "Next month",
        "products": "Designer Sarees",
        "features": "Product catalog, WhatsApp ordering",
    }
    
    result = await execute_tool_call(
        "classify_lead",
        args,
        call_id=call_id,
        recipient_phone="+919999999999",
        dry_run=True,
    )
    
    assert result["status"] == "success"
    assert result["classification"] == "warm"
    assert session.classification == "warm"


@pytest.mark.anyio
async def test_schedule_callback_async():
    call_id = "test_callback_003"
    session = get_or_create_session(call_id, "+919999999999")
    
    future_time = (datetime.now() + timedelta(days=1)).isoformat()
    args = {
        "scheduled_time_iso": future_time,
        "notes": "Discuss store architecture with partner Vikram",
    }
    
    result = await execute_tool_call(
        "schedule_callback",
        args,
        call_id=call_id,
        recipient_phone="+919999999999",
    )
    
    assert result["status"] == "success"
    assert session.scheduled_callback_iso == future_time
    assert session.callback_notes == "Discuss store architecture with partner Vikram"


def test_sqlite_persistence_roundtrip():
    call_id = "test_persistence_call_999"
    session = get_or_create_session(call_id, "+919999999999")
    session.classification = "hot"
    session.products = "Silk Sarees"
    session.budget = "₹60,000"
    session.whatsapp_mid_call_sent = True
    
    save_session_to_db(session)
    
    # Evict from in-memory cache to simulate restart
    active_sessions.pop(call_id, None)
    
    # Reload from isolated SQLite DB
    restored = get_or_create_session(call_id, "+919999999999")
    assert restored.classification == "hot"
    assert restored.products == "Silk Sarees"
    assert restored.budget == "₹60,000"
    assert restored.whatsapp_mid_call_sent is True


def test_follow_up_prompt_generation():
    transcript = "Priya: Hi! Customer: I sell sarees and need a store. Priya: Great! Budget is around 50k."
    prompt = get_follow_up_prompt(
        transcript=transcript,
        contact_number="+919999999999",
        portfolio_url="https://example.com/portfolio",
    )
    assert transcript in prompt
    assert "+919999999999" in prompt
    assert "Portfolio: https://example.com/portfolio" in prompt


@pytest.mark.anyio
async def test_non_blocking_whatsapp_dry_run():
    success = await send_whatsapp_message(
        to_number="+919999999999",
        message_body="Test non-blocking async dispatch",
        dry_run=True,
    )
    assert success is True
