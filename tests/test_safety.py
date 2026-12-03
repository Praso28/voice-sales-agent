"""Tests for date handling, honest reporting and endpoint protection."""

from datetime import datetime, timedelta
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from agent.prompt import IST, get_system_prompt
from agent.tools import execute_tool_call
from config import settings
from main import app
from services.whatsapp import send_whatsapp_message

FUTURE = (datetime.now(IST) + timedelta(days=1)).isoformat()


def test_prompt_includes_today():
    assert datetime.now(IST).strftime("%d %B %Y") in get_system_prompt()


@pytest.mark.anyio
async def test_past_callback_is_rejected():
    result = await execute_tool_call(
        "schedule_callback", {"scheduled_time_iso": "2023-10-12T10:30:00+05:30", "notes": "x"}, call_id="past"
    )
    assert result["status"] == "error"


@pytest.mark.anyio
async def test_live_callback_without_running_scheduler_is_an_error():
    result = await execute_tool_call(
        "schedule_callback", {"scheduled_time_iso": FUTURE, "notes": "x"}, call_id="nosched", dry_run=False
    )
    assert result["status"] == "error"


@pytest.mark.anyio
async def test_missing_twilio_is_not_reported_as_sent():
    with patch.object(settings, "TWILIO_ACCOUNT_SID", None):
        assert await send_whatsapp_message("+919999999999", "x", dry_run=False) is False


@pytest.mark.parametrize("method,path", [
    ("get", "/"), ("post", "/api/voice-turn"), ("post", "/api/end-call"),
    ("post", "/trigger-call"), ("post", "/vapi/webhook"),
])
def test_remote_requests_are_rejected(method, path):
    with patch.object(settings, "API_SECRET_KEY", None), patch.object(settings, "VAPI_WEBHOOK_SECRET", None):
        client = TestClient(app, base_url="https://demo.ngrok-free.app")
        kwargs = {"json": {"call_id": "x", "message": "hi"}} if method == "post" else {}
        assert getattr(client, method)(path, **kwargs).status_code == 401


def test_local_request_is_allowed_and_tunnelled_one_is_not():
    client = TestClient(app, base_url="http://127.0.0.1:8000", client=("127.0.0.1", 50000))
    assert client.get("/").status_code == 200
    assert client.get("/", headers={"x-forwarded-for": "1.2.3.4"}).status_code == 401
