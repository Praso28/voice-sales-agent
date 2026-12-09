"""Tests for limits, privacy and housekeeping that a public deployment depends on."""

import pytest
from fastapi.testclient import TestClient

import main
from config import settings
from guard import ConversationStore, RateLimiter, mask_phone

LOCAL = dict(base_url="http://127.0.0.1", client=("127.0.0.1", 5000))


def test_phone_numbers_are_masked_in_logs():
    assert mask_phone("whatsapp:+919876543210") == "+91******3210"
    assert mask_phone("12") == "***"
    assert "9876" not in mask_phone("+919876543210")


def test_rate_limiter_blocks_then_recovers(monkeypatch):
    limiter = RateLimiter(limit=2, window_seconds=60)
    limiter.check("a")
    limiter.check("a")
    with pytest.raises(Exception) as blocked:
        limiter.check("a")
    assert blocked.value.status_code == 429
    assert int(blocked.value.headers["Retry-After"]) >= 1
    limiter.check("b")  # other clients are unaffected

    now = [1000.0]
    monkeypatch.setattr("guard.time.monotonic", lambda: now[0])
    timed = RateLimiter(limit=1, window_seconds=10)
    timed.check("a")
    now[0] += 11
    timed.check("a")  # the window has passed


def test_conversation_store_expires_and_caps(monkeypatch):
    now = [0.0]
    monkeypatch.setattr("guard.time.monotonic", lambda: now[0])
    store = ConversationStore(max_calls=2, ttl_seconds=100)
    for call_id in ("a", "b", "c"):
        store[call_id] = []
        store.touch(call_id)
    store.prune()
    assert list(store) == ["b", "c"]  # oldest dropped when full
    now[0] = 500
    store.touch("c")
    store.prune()
    assert list(store) == ["c"]  # idle calls expire


def test_voice_turn_rejects_bad_input():
    client = TestClient(main.app, **LOCAL)
    too_long = "x" * (settings.MAX_MESSAGE_CHARS + 1)
    assert client.post("/api/voice-turn", json={"call_id": "ok_1", "message": too_long}).status_code == 422
    assert client.post("/api/voice-turn", json={"call_id": "ok_1", "message": ""}).status_code == 422
    assert client.post("/api/voice-turn", json={"call_id": "../etc", "message": "hi"}).status_code == 422


def test_call_stops_at_turn_limit(monkeypatch):
    monkeypatch.setattr(settings, "MAX_TURNS_PER_CALL", 2)
    main.web_conversation_history["limit_test"] = [{"role": "user", "content": "a"}, {"role": "user", "content": "b"}]
    client = TestClient(main.app, **LOCAL)
    res = client.post("/api/voice-turn", json={"call_id": "limit_test", "message": "again"})
    assert res.status_code == 429
    assert "turn limit" in res.json()["detail"]
    main.web_conversation_history.pop("limit_test")


def test_endpoint_rate_limit(monkeypatch):
    async def no_speech(text, voice=None):
        return ""

    monkeypatch.setattr(main, "rate_limiter", RateLimiter(limit=2, window_seconds=60))
    monkeypatch.setattr(main, "synthesize_speech_base64", no_speech)
    client = TestClient(main.app, **LOCAL)
    assert [client.get("/api/greeting-audio").status_code for _ in range(3)] == [200, 200, 429]


def test_security_headers_and_hidden_docs():
    client = TestClient(main.app, **LOCAL)
    res = client.get("/health")
    assert res.headers["x-content-type-options"] == "nosniff"
    assert res.headers["x-frame-options"] == "DENY"
    assert "frame-ancestors 'none'" in res.headers["content-security-policy"]
    for path in ("/docs", "/redoc", "/openapi.json"):
        assert client.get(path).status_code == 404


def test_health_and_config_warnings_never_show_secrets(monkeypatch):
    monkeypatch.setattr(settings, "AZURE_OPENAI_API_KEY", "super-secret-key-123")
    monkeypatch.setattr(settings, "TWILIO_AUTH_TOKEN", "twilio-secret-456")
    monkeypatch.setattr(settings, "API_SECRET_KEY", None)
    body = TestClient(main.app, **LOCAL).get("/health").text
    warnings = " ".join(main.config_problems())
    for secret in ("super-secret-key-123", "twilio-secret-456", settings.PILOT_PHONE_NUMBER):
        assert secret not in body and secret not in warnings
    assert "API_SECRET_KEY is not set" in warnings


def test_missing_model_key_is_reported_as_not_ready(monkeypatch):
    monkeypatch.setattr(settings, "AZURE_OPENAI_API_KEY", None)
    monkeypatch.setattr(settings, "OPENAI_API_KEY", None)
    assert any("model key" in p for p in main.config_problems())
    assert TestClient(main.app, **LOCAL).get("/health").json()["ready"] is False


def test_ready_only_with_a_model_key_and_running_scheduler(monkeypatch):
    monkeypatch.setattr(settings, "AZURE_OPENAI_API_KEY", "k")
    monkeypatch.setattr(settings, "AZURE_OPENAI_ENDPOINT", "https://example.invalid/openai/v1")
    with TestClient(main.app, **LOCAL) as client:  # runs startup, so the scheduler is up
        assert client.get("/health").json()["ready"] is True
        monkeypatch.setattr(settings, "AZURE_OPENAI_API_KEY", None)
        monkeypatch.setattr(settings, "OPENAI_API_KEY", None)
        assert client.get("/health").json()["ready"] is False
