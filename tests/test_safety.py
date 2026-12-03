"""Tests for date handling, honest reporting and endpoint protection."""

import json
from datetime import datetime, timedelta
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

import main
from agent.classifier import reply_tools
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


def test_voice_turn_streams_sentences_then_done(monkeypatch):
    """Each sentence is sent as its own audio line, and lead scoring is reported in the final line."""
    from types import SimpleNamespace as NS

    def chunk(content=None, tool_calls=None):
        return NS(choices=[NS(delta=NS(content=content, tool_calls=tool_calls))])

    replies = [chunk("Got it. We start at "), chunk("1.2L today. How"), chunk(" many?")]
    lead = NS(function=NS(arguments='{"classification": "hot", "reason": "r"}'))

    class Completions:
        async def create(self, **kwargs):
            if not kwargs.get("stream"):  # lead scoring
                return NS(choices=[NS(message=NS(tool_calls=[lead]))])

            async def stream():
                for part in replies:
                    yield part
            return stream()

    async def no_speech(text, voice=None):
        return ""

    monkeypatch.setattr(main, "get_async_llm_client", lambda: NS(chat=NS(completions=Completions())))
    monkeypatch.setattr(main, "synthesize_speech_base64", no_speech)
    client = TestClient(main.app, base_url="http://127.0.0.1", client=("127.0.0.1", 5000))
    res = client.post("/api/voice-turn", json={"call_id": "stream_test", "message": "hi"})
    lines = [json.loads(line) for line in res.text.splitlines()]

    assert [x["text"] for x in lines[:-1]] == [
        "Got it.", "We start at 1.2L today.", "How many?", "I'm sending our overview to your WhatsApp now."
    ]
    assert lines[-1]["type"] == "done"
    assert lines[-1]["classification"] == "hot"


@pytest.mark.parametrize("message, offered", [
    ("I'm driving, call me tomorrow at 10:30 am", True),
    ("kal subah 10 baje", True),
    ("రేపు మాట్లాడదాం", True),
    ("Budget is 70k and we want to launch in 2 weeks", False),
    ("About 100 designs with UPI and cash on delivery", False),
])
def test_callback_tool_only_offered_when_asked_about(message, offered):
    assert bool(reply_tools(message)) is offered
