"""Tool definitions, SQLite session store and async tool handlers for the voice agent.

Provides:
- OpenAI / Vapi compatible tool JSON schemas
- SQLite-backed call session store
- Async handlers for classify_lead and schedule_callback
"""

import asyncio
import json
import logging
import sqlite3
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Literal, Optional
from pydantic import BaseModel, Field

from business import mid_call_message
from config import settings
from services.whatsapp import delivery_mode, send_whatsapp_message
from scheduler import get_scheduler

logger = logging.getLogger(__name__)

IST = timezone(timedelta(hours=5, minutes=30))


# ---------------------------------------------------------------------------
# Call State Tracking with SQLite Persistence
# ---------------------------------------------------------------------------

class CallSession(BaseModel):
    call_id: str
    phone_number: str
    classification: Optional[Literal["hot", "warm", "cold"]] = None
    reason: Optional[str] = None
    budget: Optional[str] = None
    timeline: Optional[str] = None
    products: Optional[str] = None
    features: Optional[str] = None
    scheduled_callback_iso: Optional[str] = None
    callback_notes: Optional[str] = None
    whatsapp_mid_call_sent: bool = False
    whatsapp_post_call_sent: bool = False
    transcript: str = ""
    created_at: str = Field(default_factory=lambda: datetime.now().isoformat())


def _get_db_connection(db_path: Optional[str] = None) -> sqlite3.Connection:
    target_path = db_path or settings.DB_PATH
    conn = sqlite3.connect(target_path)
    conn.row_factory = sqlite3.Row
    return conn


def init_db(db_path: Optional[str] = None):
    """Initializes the SQLite sessions table if not already present."""
    with _get_db_connection(db_path) as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS call_sessions (
                call_id TEXT PRIMARY KEY,
                phone_number TEXT,
                classification TEXT,
                reason TEXT,
                budget TEXT,
                timeline TEXT,
                products TEXT,
                features TEXT,
                scheduled_callback_iso TEXT,
                callback_notes TEXT,
                whatsapp_mid_call_sent INTEGER,
                whatsapp_post_call_sent INTEGER,
                transcript TEXT,
                created_at TEXT
            )
        """)
        conn.commit()


# Initialize database schema on startup
try:
    init_db()
except Exception as e:
    logger.warning(f"Database initialization warning: {e}")


def save_session_to_db(session: CallSession, db_path: Optional[str] = None):
    """Persists or updates session in SQLite."""
    try:
        with _get_db_connection(db_path) as conn:
            conn.execute("""
                INSERT INTO call_sessions (
                    call_id, phone_number, classification, reason, budget, timeline,
                    products, features, scheduled_callback_iso, callback_notes,
                    whatsapp_mid_call_sent, whatsapp_post_call_sent, transcript, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(call_id) DO UPDATE SET
                    phone_number=excluded.phone_number,
                    classification=excluded.classification,
                    reason=excluded.reason,
                    budget=excluded.budget,
                    timeline=excluded.timeline,
                    products=excluded.products,
                    features=excluded.features,
                    scheduled_callback_iso=excluded.scheduled_callback_iso,
                    callback_notes=excluded.callback_notes,
                    whatsapp_mid_call_sent=excluded.whatsapp_mid_call_sent,
                    whatsapp_post_call_sent=excluded.whatsapp_post_call_sent,
                    transcript=excluded.transcript
            """, (
                session.call_id,
                session.phone_number,
                session.classification,
                session.reason,
                session.budget,
                session.timeline,
                session.products,
                session.features,
                session.scheduled_callback_iso,
                session.callback_notes,
                1 if session.whatsapp_mid_call_sent else 0,
                1 if session.whatsapp_post_call_sent else 0,
                session.transcript,
                session.created_at,
            ))
            conn.commit()
    except Exception as e:
        logger.error(f"Error saving session to DB: {e}")


def load_session_from_db(call_id: str, db_path: Optional[str] = None) -> Optional[CallSession]:
    """Loads a session from SQLite by call_id."""
    try:
        with _get_db_connection(db_path) as conn:
            cur = conn.execute("SELECT * FROM call_sessions WHERE call_id = ?", (call_id,))
            row = cur.fetchone()
            if row:
                return CallSession(
                    call_id=row["call_id"],
                    phone_number=row["phone_number"],
                    classification=row["classification"],
                    reason=row["reason"],
                    budget=row["budget"],
                    timeline=row["timeline"],
                    products=row["products"],
                    features=row["features"],
                    scheduled_callback_iso=row["scheduled_callback_iso"],
                    callback_notes=row["callback_notes"],
                    whatsapp_mid_call_sent=bool(row["whatsapp_mid_call_sent"]),
                    whatsapp_post_call_sent=bool(row["whatsapp_post_call_sent"]),
                    transcript=row["transcript"] or "",
                    created_at=row["created_at"],
                )
    except Exception as e:
        logger.error(f"Error loading session from DB: {e}")
    return None


# Memory cache for fast lookups. Sessions are also in SQLite, so the oldest can be dropped.
active_sessions: Dict[str, CallSession] = {}
MAX_CACHED_SESSIONS = 1000


def _cache(session: CallSession) -> None:
    active_sessions[session.call_id] = session
    while len(active_sessions) > MAX_CACHED_SESSIONS:
        active_sessions.pop(next(iter(active_sessions)))


def get_or_create_session(call_id: str, phone_number: str = "", db_path: Optional[str] = None) -> CallSession:
    """Retrieve existing session from cache/DB or create a new one."""
    if call_id in active_sessions:
        return active_sessions[call_id]

    db_session = load_session_from_db(call_id, db_path)
    if db_session:
        _cache(db_session)
        return db_session

    new_session = CallSession(
        call_id=call_id,
        phone_number=phone_number or settings.PILOT_PHONE_NUMBER,
    )
    _cache(new_session)
    save_session_to_db(new_session, db_path)
    return new_session


# ---------------------------------------------------------------------------
# Tool Schemas for OpenAI / Vapi Function Calling
# ---------------------------------------------------------------------------

TOOLS_DEFINITIONS: List[Dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "classify_lead",
            "description": (
                "Call this when you have gathered enough clarity to evaluate the customer's buying intent. "
                "Call exactly once per conversation. If the classification is 'hot', the backend will automatically "
                "fire a mid-call WhatsApp with our overview directly to their phone while they are still talking."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "classification": {
                        "type": "string",
                        "enum": ["hot", "warm", "cold"],
                        "description": "The lead temperature (hot: high intent/ready to buy; warm: interested but has hurdle/needs callback; cold: low intent/not ready).",
                    },
                    "reason": {
                        "type": "string",
                        "description": "Concise 1-sentence justification for the classification.",
                    },
                    "budget": {
                        "type": "string",
                        "description": "Mentioned or implied budget range (or 'Not mentioned').",
                    },
                    "timeline": {
                        "type": "string",
                        "description": "Desired launch timeline (e.g., '2 weeks', 'Next month', 'Unknown').",
                    },
                    "products": {
                        "type": "string",
                        "description": "Products/services they sell or plan to sell.",
                    },
                    "features": {
                        "type": "string",
                        "description": "Key features requested (e.g., 'Payments, inventory, mobile UI').",
                    },
                },
                "required": [
                    "classification",
                    "reason",
                    "budget",
                    "timeline",
                    "products",
                    "features",
                ],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "schedule_callback",
            "description": (
                "Call this whenever the prospect specifies a time for a callback (e.g., 'call me tomorrow morning at 10', "
                "'next Monday 3 PM'). Converts their spoken time to an ISO 8601 string with Indian Standard Time (+05:30)."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "scheduled_time_iso": {
                        "type": "string",
                        "description": "ISO 8601 formatted datetime with IST offset, e.g. '2026-08-23T10:00:00+05:30'.",
                    },
                    "notes": {
                        "type": "string",
                        "description": "Context and specific points discussed to reference during the callback.",
                    },
                },
                "required": ["scheduled_time_iso", "notes"],
            },
        },
    },
]


# ---------------------------------------------------------------------------
# Tool Execution Logic (Async + Non-blocking)
# ---------------------------------------------------------------------------

async def handle_classify_lead(
    call_id: str,
    classification: Literal["hot", "warm", "cold"],
    reason: str,
    budget: str,
    timeline: str,
    products: str,
    features: str,
    recipient_phone: Optional[str] = None,
    dry_run: Optional[bool] = None,
) -> Dict[str, Any]:
    """Handles classify_lead execution asynchronously."""
    session = get_or_create_session(call_id, recipient_phone or "")
    session.classification = classification
    session.reason = reason
    session.budget = budget
    session.timeline = timeline
    session.products = products
    session.features = features

    logger.info(
        f"🎯 [CLASSIFICATION] Call {call_id} classified as {classification.upper()}. Reason: {reason}"
    )

    whatsapp = None  # "sent", "simulated" or "failed" when a send is attempted
    # Mid-call action on HOT intent
    if classification == "hot" and not session.whatsapp_mid_call_sent:
        target_number = recipient_phone or session.phone_number or settings.PILOT_PHONE_NUMBER
        message = mid_call_message(products, settings.MY_CONTACT_NUMBER, settings.PORTFOLIO_URL)
        mode = delivery_mode(dry_run)
        success = await send_whatsapp_message(to_number=target_number, message_body=message, dry_run=dry_run)
        session.whatsapp_mid_call_sent = success
        whatsapp = ("simulated" if mode == "simulated" else "sent") if success else "failed"

    save_session_to_db(session)

    return {
        "status": "success",
        "classification": classification,
        "whatsapp": whatsapp,
        "message": f"Lead classified as {classification}."
        + (f" WhatsApp overview: {whatsapp}." if whatsapp else ""),
    }


async def handle_schedule_callback(
    call_id: str,
    scheduled_time_iso: str,
    notes: str,
    recipient_phone: Optional[str] = None,
    dry_run: Optional[bool] = None,
) -> Dict[str, Any]:
    """Books a callback. Reports an error if nothing could be booked."""
    session = get_or_create_session(call_id, recipient_phone or "")

    def failed(reason: str) -> Dict[str, Any]:
        logger.warning(f"Callback not booked for {call_id}: {reason}")
        return {"status": "error", "message": f"Callback NOT booked: {reason}"}

    try:
        when = datetime.fromisoformat(scheduled_time_iso)
    except (TypeError, ValueError):
        return failed("the time was not a valid ISO 8601 datetime. Ask the caller to confirm it.")
    if when.tzinfo is None:
        when = when.replace(tzinfo=IST)
    if when <= datetime.now(IST):
        return failed("that time is in the past. Ask the caller for a future time.")

    simulated = settings.DRY_RUN if dry_run is None else dry_run
    if not simulated:
        target = recipient_phone or session.phone_number or settings.PILOT_PHONE_NUMBER
        try:
            if not get_scheduler().add_callback_job(target_phone=target, run_date=when, notes=notes):
                return failed("the scheduler is not running.")
        except Exception as e:
            return failed(f"the scheduler rejected it ({e}).")

    session.scheduled_callback_iso = scheduled_time_iso
    session.callback_notes = notes
    save_session_to_db(session)

    human_time = when.astimezone(IST).strftime("%A, %d %B at %I:%M %p IST")
    return {
        "status": "success",
        "simulated": simulated,
        "scheduled_time": scheduled_time_iso,
        "human_readable_time": human_time,
        "message": f"Callback {'simulated' if simulated else 'booked'} for {human_time}.",
    }


async def execute_tool_call(
    name: str,
    args: Dict[str, Any],
    call_id: str = "default_call",
    recipient_phone: Optional[str] = None,
    dry_run: Optional[bool] = None,
) -> Dict[str, Any]:
    """Universal async dispatcher for tool calls from Vapi."""
    if name == "classify_lead":
        return await handle_classify_lead(
            call_id=call_id,
            classification=args.get("classification", "warm"),
            reason=args.get("reason", "N/A"),
            budget=args.get("budget", "N/A"),
            timeline=args.get("timeline", "N/A"),
            products=args.get("products", "N/A"),
            features=args.get("features", "N/A"),
            recipient_phone=recipient_phone,
            dry_run=dry_run,
        )
    elif name == "schedule_callback":
        return await handle_schedule_callback(
            call_id=call_id,
            scheduled_time_iso=args.get("scheduled_time_iso", ""),
            notes=args.get("notes", ""),
            recipient_phone=recipient_phone,
            dry_run=dry_run,
        )
    else:
        return {"status": "error", "message": f"Unknown tool: {name}"}


def execute_tool_call_sync(
    name: str,
    args: Dict[str, Any],
    call_id: str = "default_call",
    recipient_phone: Optional[str] = None,
    dry_run: Optional[bool] = None,
) -> Dict[str, Any]:
    """Synchronous dispatcher for tests and CLI REPL."""
    try:
        loop = asyncio.get_event_loop()
        if loop.is_running():
            import concurrent.futures
            with concurrent.futures.ThreadPoolExecutor() as pool:
                future = pool.submit(
                    asyncio.run,
                    execute_tool_call(name, args, call_id, recipient_phone, dry_run)
                )
                return future.result()
        else:
            return loop.run_until_complete(
                execute_tool_call(name, args, call_id, recipient_phone, dry_run)
            )
    except RuntimeError:
        return asyncio.run(
            execute_tool_call(name, args, call_id, recipient_phone, dry_run)
        )
