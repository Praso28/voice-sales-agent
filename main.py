"""FastAPI backend for the multilingual voice sales agent.

Routes:
- / and /voice-call: browser voice simulator
- /api/voice-turn: one dialogue turn with tool calling, streamed sentence by sentence
- /api/end-call: post-call WhatsApp follow-up
- /trigger-call: outbound call through Vapi (API key checked if configured)
- /vapi/webhook: mid-call tool execution and end-of-call reports
- /health: service status
"""

import hmac
import html
import asyncio
import json
import logging
import os
import re
import time
from contextlib import asynccontextmanager
from typing import Any, Dict, List, Optional

import httpx
from fastapi import FastAPI, HTTPException, Request, BackgroundTasks, Header, Depends, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse, StreamingResponse
from pydantic import BaseModel, Field

from business import AGENT_NAME, BUSINESS_NAME, GREETING, mid_call_message
from config import settings
from guard import ConversationStore, RateLimiter, mask_phone
from scheduler import get_scheduler
from agent.tools import (
    execute_tool_call,
    get_or_create_session,
    save_session_to_db,
    active_sessions,
)
from agent.classifier import ANNOUNCEMENTS, REPLY_NOTE, classify, reply_tools
from agent.prompt import get_system_prompt, get_follow_up_prompt
from services.whatsapp import delivery_mode, send_whatsapp_message
from services.vapi import place_call
from services.tts import detect_language_script, synthesize_speech_base64
from agent.llm import get_async_llm_client, get_model_name, is_azure_configured

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("voice_agent")

# Conversation history cache for interactive web sessions
web_conversation_history = ConversationStore(settings.MAX_LIVE_CALLS, settings.CALL_IDLE_SECONDS)
rate_limiter = RateLimiter(settings.RATE_LIMIT_PER_MINUTE)


# ---------------------------------------------------------------------------
# Lifespan Management
# ---------------------------------------------------------------------------

@asynccontextmanager
async def lifespan(app: FastAPI):
    for problem in config_problems():
        logger.warning(f"⚠️ Config: {problem}")
    scheduler = get_scheduler()
    scheduler.start()
    logger.info("🚀 Voice agent backend initialized with persistent SQLite jobstore.")
    yield
    scheduler.shutdown()
    logger.info("🛑 Voice agent backend shutdown cleanly.")


app = FastAPI(
    title=f"{BUSINESS_NAME} Voice Agent",
    version="1.0.0",
    description="Voice and WhatsApp sales agent proof of concept",
    lifespan=lifespan,
    docs_url=None, redoc_url=None, openapi_url=None,  # no public API explorer
)

CONTENT_SECURITY_POLICY = (
    "default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; "
    "img-src 'self' data:; media-src 'self' data: blob:; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'"
)


@app.middleware("http")
async def security_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "no-referrer")
    response.headers.setdefault("Content-Security-Policy", CONTENT_SECURITY_POLICY)
    return response

# Configurable CORS origins
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.ALLOWED_HOSTS,
    allow_credentials=True,
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["*"],
)


# ---------------------------------------------------------------------------
# Security Dependencies
# ---------------------------------------------------------------------------

def _is_local(request: Request) -> bool:
    """True only for a direct request from this machine (not through a tunnel or proxy)."""
    forwarded = any(h in request.headers for h in ("x-forwarded-for", "x-forwarded-host", "forwarded"))
    client = request.client.host if request.client else ""
    return (
        not forwarded
        and client in ("127.0.0.1", "::1")
        and request.url.hostname in ("127.0.0.1", "localhost", "::1")
    )


def _matches(given: Optional[str], expected: Optional[str]) -> bool:
    return bool(given and expected) and hmac.compare_digest(given.encode(), expected.encode())


async def require_local_or_api_key(request: Request, x_api_key: Optional[str] = Header(None)):
    """Local requests are allowed; anything else needs the X-API-Key header."""
    if _is_local(request) or _matches(x_api_key, settings.API_SECRET_KEY):
        return True
    logger.warning("⛔ Rejected unauthorized request.")
    raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid or missing X-API-Key header")


async def limit_rate(request: Request):
    """Caps requests per client, since every turn spends model and speech credits."""
    rate_limiter.check(request.client.host if request.client else "unknown")


def config_problems() -> List[str]:
    """Settings that are missing or inconsistent, as plain sentences (never values)."""
    problems = []
    if not is_azure_configured() and not settings.OPENAI_API_KEY:
        problems.append("No model key is set, so conversations will fail.")
    if not settings.API_SECRET_KEY:
        problems.append("API_SECRET_KEY is not set, so only requests from this machine are accepted.")
    if settings.VAPI_API_KEY:
        if not settings.VAPI_WEBHOOK_SECRET:
            problems.append("VAPI_WEBHOOK_SECRET is not set, so the Vapi webhook only accepts local requests.")
        if not settings.VAPI_ASSISTANT_ID or not settings.VAPI_PHONE_NUMBER_ID:
            problems.append("Vapi is set up halfway: VAPI_ASSISTANT_ID or VAPI_PHONE_NUMBER_ID is missing.")
        if not settings.SERVER_BASE_URL:
            problems.append("SERVER_BASE_URL is not set, so Vapi cannot reach the webhook.")
    if delivery_mode() == "unconfigured":
        problems.append("Twilio is not configured, so WhatsApp messages cannot be sent.")
    return problems


async def verify_webhook_secret(request: Request, x_vapi_secret: Optional[str] = Header(None)):
    """Remote webhook calls must carry the shared secret."""
    if settings.VAPI_WEBHOOK_SECRET:
        allowed = _matches(x_vapi_secret, settings.VAPI_WEBHOOK_SECRET)
    else:
        allowed = _is_local(request)
    if not allowed:
        logger.warning("⛔ Unauthorized Vapi webhook attempt.")
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid or missing X-Vapi-Secret header")
    return True


# ---------------------------------------------------------------------------
# Request Schemas
# ---------------------------------------------------------------------------

class TriggerCallRequest(BaseModel):
    phone_number: Optional[str] = None
    customer_name: Optional[str] = "Valued Prospect"


class VoiceTurnRequest(BaseModel):
    call_id: str = Field(pattern=r"^[A-Za-z0-9_-]{1,64}$")
    message: str = Field(min_length=1, max_length=settings.MAX_MESSAGE_CHARS)
    recipient_phone: Optional[str] = None


class EndCallRequest(BaseModel):
    call_id: str = Field(pattern=r"^[A-Za-z0-9_-]{1,64}$")
    recipient_phone: Optional[str] = None


# ---------------------------------------------------------------------------
# Web Voice Console & UI Routes (Zero-Cost Live Voice Simulator)
# ---------------------------------------------------------------------------

@app.get("/", response_class=HTMLResponse, dependencies=[Depends(require_local_or_api_key)])
@app.get("/voice-call", response_class=HTMLResponse, dependencies=[Depends(require_local_or_api_key)])
async def serve_voice_studio():
    """Serves the interactive voice telephony web console."""
    template_path = os.path.join(os.path.dirname(__file__), "templates", "index.html")
    if os.path.exists(template_path):
        with open(template_path, "r", encoding="utf-8") as f:
            content = f.read()
            for token, value in {
                "{{PILOT_PHONE_NUMBER}}": settings.PILOT_PHONE_NUMBER,
                "{{BUSINESS_NAME}}": BUSINESS_NAME,
                "{{AGENT_NAME}}": AGENT_NAME,
                "{{GREETING}}": GREETING,
            }.items():
                content = content.replace(token, html.escape(value))
            return HTMLResponse(content=content)
    return HTMLResponse("<h1>Voice Agent API</h1><p>Template not found.</p>")


@app.get("/health")
async def health_check():
    """Health check and active session summary."""
    return {
        "status": "healthy",
        "service": "voice-agent",
        "active_sessions": len(active_sessions),
        "scheduler_running": get_scheduler().scheduler.running,
        "ready": not any("model" in p for p in config_problems()) and get_scheduler().scheduler.running,
        "whatsapp": delivery_mode(),
        "warnings": len(config_problems()),
    }


@app.get("/api/greeting-audio", dependencies=[Depends(require_local_or_api_key), Depends(limit_rate)])
async def get_greeting_audio():
    """Returns the opening greeting audio synthesized with Microsoft Neural Indian female voice."""
    greeting = GREETING
    audio_base64 = await synthesize_speech_base64(greeting, voice="en-IN-NeerjaNeural")
    return {
        "text": greeting,
        "audio_base64": audio_base64,
    }


def _format_history_transcript(history_list: List[Any]) -> str:
    lines = []
    for m in history_list:
        if isinstance(m, dict):
            role = m.get("role")
            content = m.get("content")
        else:
            role = getattr(m, "role", None)
            content = getattr(m, "content", None)
        if role in ["user", "assistant"] and content and isinstance(content, str):
            speaker = AGENT_NAME if role == "assistant" else "Customer"
            lines.append(f"{speaker}: {content}")
    return "\n".join(lines)


# A spoken chunk ends at punctuation followed by a space (so "1.2L" stays whole) or at a dash
SENTENCE_END = re.compile(r"[.!?।](?=\s)|—")
background_turns: set = set()


async def _stream_completion(client, history, on_text, **kwargs):
    """Streams one completion. Passes text to on_text and returns (text, tool_calls)."""
    stream = await client.chat.completions.create(
        model=get_model_name(),
        messages=history,
        temperature=0.7,
        max_completion_tokens=250,
        stream=True,
        **kwargs,
    )
    text, calls = "", {}
    async for chunk in stream:
        if not chunk.choices:
            continue
        delta = chunk.choices[0].delta
        if delta.content:
            text += delta.content
            on_text(delta.content)
        for part in delta.tool_calls or []:
            call = calls.setdefault(
                part.index, {"id": "", "type": "function", "function": {"name": "", "arguments": ""}}
            )
            call["id"] = part.id or call["id"]
            if part.function:
                call["function"]["name"] += part.function.name or ""
                call["function"]["arguments"] += part.function.arguments or ""
    return text, [calls[i] for i in sorted(calls)]


async def _run_voice_turn(call_id: str, user_text: str, events: asyncio.Queue):
    """Produces one reply. Each finished sentence is queued for speech while the model is still writing."""
    recipient_phone = settings.PILOT_PHONE_NUMBER  # simulator never targets other numbers
    started = time.perf_counter()
    buffer, spoken = "", []

    def elapsed() -> int:
        return round((time.perf_counter() - started) * 1000)

    first_sentence_ms = None

    def speak(sentence: str):
        nonlocal first_sentence_ms
        sentence = sentence.strip()
        if not sentence:
            return
        if first_sentence_ms is None:
            first_sentence_ms = elapsed()
        spoken.append(sentence)
        events.put_nowait((sentence, asyncio.create_task(synthesize_speech_base64(sentence))))

    def on_text(piece: str):
        nonlocal buffer
        buffer += piece
        while (end := SENTENCE_END.search(buffer)):
            speak(buffer[:end.end()])
            buffer = buffer[end.end():]

    def flush():
        nonlocal buffer
        speak(buffer)
        buffer = ""

    try:
        session = get_or_create_session(call_id, recipient_phone)
        if call_id not in web_conversation_history:
            web_conversation_history[call_id] = [
                {"role": "system", "content": f"{get_system_prompt()}\n\n{REPLY_NOTE}"},
                {"role": "assistant", "content": GREETING},
            ]
        history = web_conversation_history[call_id]
        web_conversation_history.touch(call_id)
        history.append({"role": "user", "content": user_text})

        client = get_async_llm_client()
        # Scoring runs beside the reply so the caller is not kept waiting for it
        scoring = asyncio.create_task(classify(client, list(history)))
        text, tool_calls = await _stream_completion(
            client, history, on_text, **reply_tools(user_text)
        )
        flush()
        tool_events = []
        mid_call_whatsapp_body = None

        if tool_calls:
            tool_messages = []
            for tool_call in tool_calls:
                fn_name = tool_call["function"]["name"]
                try:
                    fn_args = json.loads(tool_call["function"]["arguments"])
                except Exception:
                    fn_args = {}

                tool_result = await execute_tool_call(
                    name=fn_name,
                    args=fn_args,
                    call_id=call_id,
                    recipient_phone=recipient_phone,
                    dry_run=True,
                )
                tool_events.append({"name": fn_name, "args": fn_args, "result": tool_result})

                tool_messages.append({
                    "role": "tool",
                    "tool_call_id": tool_call["id"],
                    "name": fn_name,
                    "content": json.dumps(tool_result),
                })

            history.append({"role": "assistant", "content": text or None, "tool_calls": tool_calls})
            history.extend(tool_messages)

            # The verbal reply that follows the tool results
            text, _ = await _stream_completion(client, history, on_text)
            flush()

        llm_ms = elapsed()

        try:
            lead = await scoring
            if lead:
                result = await execute_tool_call(
                    name="classify_lead", args=lead, call_id=call_id,
                    recipient_phone=recipient_phone, dry_run=True,
                )
                tool_events.append({"name": "classify_lead", "args": lead, "result": result})
                if result.get("whatsapp"):
                    mid_call_whatsapp_body = mid_call_message(
                        lead.get("products", "your brand"),
                        settings.MY_CONTACT_NUMBER,
                        settings.PORTFOLIO_URL,
                    )
                if result.get("whatsapp") in ("sent", "simulated"):
                    announcement = ANNOUNCEMENTS[detect_language_script(" ".join(spoken))]
                    speak(announcement)
                    text = f"{text} {announcement}".strip()
        except Exception as e:
            logger.error(f"Lead scoring failed: {e}")

        history.append({"role": "assistant", "content": text})

        session.transcript = _format_history_transcript(history)
        save_session_to_db(session)

        events.put_nowait({
            "type": "done",
            "assistant_text": " ".join(spoken),
            "timings": {"first_sentence_ms": first_sentence_ms, "llm_ms": llm_ms},
            "tool_events": tool_events,
            "classification": session.classification,
            "mid_call_whatsapp": mid_call_whatsapp_body,
            "mid_call_whatsapp_status": next(
                (e["result"]["whatsapp"] for e in tool_events if e["result"].get("whatsapp")), None
            ),
            "session_state": {
                "products": session.products,
                "budget": session.budget,
                "timeline": session.timeline,
                "features": session.features,
            },
        })
    except Exception as e:
        logger.error(f"Error in voice turn: {e}")
        events.put_nowait({"type": "error"})


@app.post("/api/voice-turn", dependencies=[Depends(require_local_or_api_key), Depends(limit_rate)])
async def handle_voice_turn(payload: VoiceTurnRequest):
    """Streams one dialogue turn as JSON lines: an "audio" line per sentence, then "done" or "error"."""
    web_conversation_history.prune()
    history = web_conversation_history.get(payload.call_id)
    if history is not None and web_conversation_history.turns(history) >= settings.MAX_TURNS_PER_CALL:
        raise HTTPException(status_code=429, detail="This call has reached its turn limit. Start a new call.")
    events: asyncio.Queue = asyncio.Queue()
    # Runs on its own so tools and the transcript still complete if the browser disconnects
    task = asyncio.create_task(_run_voice_turn(payload.call_id, payload.message.strip(), events))
    background_turns.add(task)
    task.add_done_callback(background_turns.discard)

    async def lines():
        while True:
            item = await events.get()
            if isinstance(item, tuple):
                sentence, speech = item
                item = {"type": "audio", "text": sentence, "audio_base64": await speech}
            yield json.dumps(item, ensure_ascii=False) + "\n"
            if item["type"] != "audio":
                return

    return StreamingResponse(lines(), media_type="application/x-ndjson")


@app.post("/api/end-call", dependencies=[Depends(require_local_or_api_key), Depends(limit_rate)])
async def handle_end_call(payload: EndCallRequest):
    """Ends the live web call and generates the post-call WhatsApp follow-up."""
    call_id = payload.call_id
    recipient_phone = settings.PILOT_PHONE_NUMBER
    session = get_or_create_session(call_id, recipient_phone)

    history = web_conversation_history.get(call_id, [])
    formatted_transcript = _format_history_transcript(history) or session.transcript or "Call completed."

    client = get_async_llm_client()
    model_name = get_model_name()
    prompt = get_follow_up_prompt(
        transcript=formatted_transcript,
        contact_number=settings.MY_CONTACT_NUMBER,
        portfolio_url=settings.PORTFOLIO_URL,
    )

    try:
        response = await client.chat.completions.create(
            model=model_name,
            messages=[
                {"role": "system", "content": "You are a professional assistant creating WhatsApp follow-up messages."},
                {"role": "user", "content": prompt},
            ],
            temperature=0.6,
        )
        follow_up = response.choices[0].message.content or ""
        # The browser simulator never sends a real message
        await send_whatsapp_message(to_number=recipient_phone, message_body=follow_up, dry_run=True)

        return {
            "status": "success",
            "follow_up_message": follow_up,
            "delivery": "simulated",
        }
    except Exception as e:
        logger.error(f"Error generating follow-up: {e}")
        raise HTTPException(status_code=500, detail=str(e))


# ---------------------------------------------------------------------------
# Vapi Telephony Outbound & Webhook Routes
# ---------------------------------------------------------------------------

@app.post("/trigger-call", dependencies=[Depends(require_local_or_api_key), Depends(limit_rate)])
async def trigger_outbound_call(payload: TriggerCallRequest):
    """Triggers an autonomous outbound call via Vapi API."""
    target_phone = payload.phone_number or settings.PILOT_PHONE_NUMBER

    if not settings.VAPI_API_KEY:
        raise HTTPException(
            status_code=400,
            detail="VAPI_API_KEY is not configured in .env",
        )

    if not settings.VAPI_PHONE_NUMBER_ID or not settings.VAPI_ASSISTANT_ID:
        raise HTTPException(
            status_code=400,
            detail="VAPI_PHONE_NUMBER_ID or VAPI_ASSISTANT_ID is not configured. Please run setup_vapi.py first.",
        )

    logger.info(f"📞 Dispatching outbound call to {mask_phone(target_phone)} via Vapi...")

    try:
        call_data = await place_call(target_phone, payload.customer_name)
        call_id = call_data.get("id", "unknown_call")
        get_or_create_session(call_id=call_id, phone_number=target_phone)
        logger.info(f"✅ Call successfully initiated! Call ID: {call_id}")
        return {
            "status": "success",
            "message": f"Call initiated to {target_phone}",
            "call_id": call_id,
            "data": call_data,
        }
    except httpx.HTTPStatusError as e:
        logger.error(f"❌ Vapi API Error ({e.response.status_code}): {e.response.text}")
        raise HTTPException(
            status_code=e.response.status_code,
            detail=f"Vapi Error: {e.response.text}",
        )
    except Exception as e:
        logger.error(f"❌ Failed to trigger call: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/vapi/webhook", dependencies=[Depends(verify_webhook_secret)])
async def vapi_webhook(request: Request, background_tasks: BackgroundTasks):
    """Central webhook receiver for Vapi mid-call tool execution and end-of-call reporting."""
    payload = await request.json()
    message = payload.get("message", payload)
    msg_type = message.get("type")

    logger.info(f"📥 Received Vapi Webhook event: {msg_type}")

    call_info = message.get("call", {})
    call_id = call_info.get("id", "default_call")
    customer_info = call_info.get("customer", {})
    customer_number = customer_info.get("number", settings.PILOT_PHONE_NUMBER)

    if msg_type == "tool-calls":
        tool_calls = message.get("toolCalls", [])
        results = []

        for tc in tool_calls:
            tc_id = tc.get("id")
            fn = tc.get("function", {})
            fn_name = fn.get("name")
            fn_args = fn.get("arguments", {})

            if isinstance(fn_args, str):
                try:
                    fn_args = json.loads(fn_args)
                except Exception:
                    fn_args = {}

            logger.info(f"⚡ Processing Async Tool Call: {fn_name} with args: {fn_args}")

            tool_result = await execute_tool_call(
                name=fn_name,
                args=fn_args,
                call_id=call_id,
                recipient_phone=customer_number,
            )

            results.append({
                "toolCallId": tc_id,
                "result": json.dumps(tool_result),
            })

        return {"results": results}

    elif msg_type == "end-of-call-report":
        transcript = message.get("transcript", "")
        summary = message.get("summary", "")
        logger.info(f"📊 Call Ended for {call_id}. Generating personalized follow-up...")

        session = get_or_create_session(call_id, customer_number)
        session.transcript = transcript or summary
        save_session_to_db(session)

        background_tasks.add_task(
            _process_post_call_follow_up,
            call_id=call_id,
            transcript=transcript or summary,
            customer_number=customer_number,
        )

        return {"status": "received"}

    elif msg_type == "status-update":
        status_text = message.get("status")
        logger.info(f"ℹ️ Call {call_id} status updated to: {status_text}")
        return {"status": "ok"}

    return {"status": "ignored"}


async def _process_post_call_follow_up(call_id: str, transcript: str, customer_number: str):
    """Generates context-rich follow-up and dispatches final WhatsApp message asynchronously."""
    session = get_or_create_session(call_id, customer_number)

    if session.whatsapp_post_call_sent:
        return

    if not transcript:
        transcript = f"Prospect call regarding e-commerce website development. Classification: {session.classification or 'Warm'}."

    logger.info(f"🤖 Generating AI follow-up for {mask_phone(customer_number)} from transcript...")

    client = get_async_llm_client()
    model_name = get_model_name()
    prompt = get_follow_up_prompt(
        transcript=transcript,
        contact_number=settings.MY_CONTACT_NUMBER,
        portfolio_url=settings.PORTFOLIO_URL,
    )

    try:
        response = await client.chat.completions.create(
            model=model_name,
            messages=[
                {"role": "system", "content": "You are a professional assistant creating WhatsApp follow-up messages."},
                {"role": "user", "content": prompt},
            ],
            temperature=0.6,
        )
        whatsapp_body = response.choices[0].message.content or ""
        if not await send_whatsapp_message(to_number=customer_number, message_body=whatsapp_body):
            logger.error(f"❌ Post-call WhatsApp was not sent to {mask_phone(customer_number)}.")
            return
        session.whatsapp_post_call_sent = True
        save_session_to_db(session)
        logger.info(f"✅ Post-call WhatsApp handled for {mask_phone(customer_number)} ({delivery_mode()}).")
    except Exception as e:
        logger.error(f"❌ Failed to generate post-call follow-up: {e}")
