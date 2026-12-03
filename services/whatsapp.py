"""WhatsApp messaging service using Twilio API with non-blocking async execution and retry resilience."""

import asyncio
import logging
import os
import sys
from typing import Optional
from config import settings

if sys.platform == "win32":
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

logger = logging.getLogger(__name__)


def _safe_log_print(text: str):
    """Safely prints text to console without throwing Windows charmap encoding errors."""
    try:
        print(text)
    except Exception:
        try:
            print(text.encode("ascii", errors="replace").decode("ascii"))
        except Exception:
            pass


def format_whatsapp_number(raw_number: str) -> str:
    """Formats phone number to whatsapp:+E164 format."""
    num = raw_number.strip()
    if not num.startswith("whatsapp:"):
        if not num.startswith("+"):
            num = f"+{num}"
        return f"whatsapp:{num}"
    return num


def _send_twilio_sync(recipient: str, sender: str, message_body: str) -> str:
    """Synchronous Twilio SDK invocation meant to run in a worker thread."""
    from twilio.rest import Client
    client = Client(settings.TWILIO_ACCOUNT_SID, settings.TWILIO_AUTH_TOKEN)
    msg = client.messages.create(
        from_=sender,
        body=message_body,
        to=recipient,
    )
    return msg.sid


def delivery_mode(dry_run: Optional[bool] = None) -> str:
    """Returns "simulated", "live" or "unconfigured" for a send with this setting."""
    if dry_run is None:
        dry_run = settings.DRY_RUN or os.environ.get("DRY_RUN", "false").lower() in ["1", "true", "yes"]
    if dry_run:
        return "simulated"
    if settings.TWILIO_ACCOUNT_SID and settings.TWILIO_AUTH_TOKEN:
        return "live"
    return "unconfigured"


async def send_whatsapp_message(
    to_number: str,
    message_body: str,
    dry_run: Optional[bool] = None,
    max_retries: int = 2,
) -> bool:
    """Asynchronously sends a WhatsApp message via Twilio API without blocking the event loop."""
    recipient = format_whatsapp_number(to_number)
    sender = settings.TWILIO_WA_FROM

    mode = delivery_mode(dry_run)
    if mode == "unconfigured":
        logger.error("WhatsApp not sent: Twilio credentials are missing.")
        return False

    if mode == "live":
        for attempt in range(1, max_retries + 2):
            try:
                # Offload blocking network call to thread pool
                sid = await asyncio.to_thread(_send_twilio_sync, recipient, sender, message_body)
                logger.info(f"✅ [TWILIO WHATSAPP SENT] Attempt {attempt} | SID: {sid} -> {recipient}")
                _safe_log_print(f"\n📲 [WHATSAPP SENT via Twilio -> {recipient}]:\n{message_body}\n")
                return True
            except Exception as e:
                logger.warning(f"⚠️ [TWILIO WHATSAPP ATTEMPT {attempt} FAILED]: {e}")
                if attempt <= max_retries:
                    # Non-blocking async sleep
                    await asyncio.sleep(0.5 * attempt)
                else:
                    logger.error(f"❌ [TWILIO WHATSAPP FAILED PERMANENTLY]: {e}")
                    _safe_log_print(f"\n⚠️ [WHATSAPP ERROR] Failed after {max_retries + 1} attempts: {e}\n[Payload]:\n{message_body}\n")
                    return False
        return False
    else:
        # Dry-run / Pilot simulation mode
        logger.info(f"ℹ️ [WHATSAPP SIMULATED -> {recipient}]:")
        _safe_log_print(f"\n📲 [WHATSAPP SIMULATED -> {recipient}]:\n{message_body}\n")
        return True


def send_whatsapp_message_sync(
    to_number: str,
    message_body: str,
    dry_run: Optional[bool] = None,
    max_retries: int = 2,
) -> bool:
    """Synchronous helper for REPL and test environments."""
    try:
        loop = asyncio.get_event_loop()
        if loop.is_running():
            import concurrent.futures
            with concurrent.futures.ThreadPoolExecutor() as pool:
                future = pool.submit(asyncio.run, send_whatsapp_message(to_number, message_body, dry_run, max_retries))
                return future.result()
        else:
            return loop.run_until_complete(send_whatsapp_message(to_number, message_body, dry_run, max_retries))
    except RuntimeError:
        return asyncio.run(send_whatsapp_message(to_number, message_body, dry_run, max_retries))
