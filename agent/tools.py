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
from datetime import datetime
from typing import Any, Dict, List, Literal, Optional
from pydantic import BaseModel, Field

from business import mid_call_message
from config import settings
from services.whatsapp import send_whatsapp_message, send_whatsapp_message_sync
from scheduler import get_scheduler

logger = logging.getLogger(__name__)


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


# Memory cache for fast lookups
active_sessions: Dict[str, CallSession] = {}


def get_or_create_session(call_id: str, phone_number: str = "", db_path: Optional[str] = None) -> CallSession:
    """Retrieve existing session from cache/DB or create a new one."""
    if call_id in active_sessions:
        return active_sessions[call_id]

    db_session = load_session_from_db(call_id, db_path)
    if db_session:
        active_sessions[call_id] = db_session
        return db_session

    new_session = CallSession(
        call_id=call_id,
        phone_number=phone_number or settings.PILOT_PHONE_NUMBER,
    )
    active_sessions[call_id] = new_session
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

    wa_result_text = ""
    # Mid-call action on HOT intent
    if classification == "hot" and not session.whatsapp_mid_call_sent:
        target_number = recipient_phone or session.phone_number or settings.PILOT_PHONE_NUMBER
        message = mid_call_message(products, settings.MY_CONTACT_NUMBER, settings.PORTFOLIO_URL)
        success = await send_whatsapp_message(to_number=target_number, message_body=message, dry_run=dry_run)
        session.whatsapp_mid_call_sent = success
        if success:
            wa_result_text = " Mid-call WhatsApp portfolio successfully delivered to customer."
        else:
            wa_result_text = " WhatsApp dispatch logged."

    save_session_to_db(session)

    return {
        "status": "success",
        "classification": classification,
        "message": f"Lead classified as {classification}.{wa_result_text}",
    }


async def handle_schedule_callback(
    call_id: str,
    scheduled_time_iso: str,
    notes: str,
    recipient_phone: Optional[str] = None,
) -> Dict[str, Any]:
    """Handles schedule_callback execution asynchronously."""
    session = get_or_create_session(call_id, recipient_phone or "")
    session.scheduled_callback_iso = scheduled_time_iso
    session.callback_notes = notes

    logger.info(
        f"📅 [SCHEDULE CALLBACK] Call {call_id} scheduled for {scheduled_time_iso}. Notes: {notes}"
    )

    human_time = scheduled_time_iso
    try:
        dt = datetime.fromisoformat(scheduled_time_iso)
        human_time = dt.strftime("%A, %d %B at %I:%M %p IST")
        scheduler = get_scheduler()
        target_num = recipient_phone or session.phone_number or settings.PILOT_PHONE_NUMBER
        scheduler.add_callback_job(target_phone=target_num, run_date=dt, notes=notes)
    except Exception as e:
        logger.warning(f"Error parsing date or adding scheduler job: {e}")

    save_session_to_db(session)

    return {
        "status": "success",
        "scheduled_time": scheduled_time_iso,
        "human_readable_time": human_time,
        "message": f"Callback successfully scheduled for {human_time}.",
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
