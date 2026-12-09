"""Production persistent async scheduler for booking and triggering callbacks using APScheduler and SQLite."""

import logging
import os
from datetime import datetime
from typing import Optional
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.jobstores.sqlalchemy import SQLAlchemyJobStore
from config import settings
from guard import mask_phone
from services.vapi import is_vapi_configured, place_call

logger = logging.getLogger(__name__)


async def _execute_callback_job(target_phone: str, notes: str):
    """Runs when a callback is due. Places the call if Vapi is configured."""
    logger.info(f"⏰ Callback due for {mask_phone(target_phone)}.")
    if settings.DRY_RUN or not is_vapi_configured():
        logger.warning("Callback not dialled: DRY_RUN is on or Vapi is not configured.")
        return
    try:
        call = await place_call(target_phone)
        logger.info(f"📞 Callback call started: {call.get('id')}")
    except Exception as e:
        logger.error(f"Callback call failed for {mask_phone(target_phone)}: {e}")


class CallbackScheduler:
    def __init__(self, db_path: Optional[str] = None):
        database_path = db_path or settings.DB_PATH
        # Format sqlite connection URL
        if database_path == ":memory:":
            db_url = "sqlite:///:memory:"
        else:
            db_url = f"sqlite:///{database_path}"

        jobstores = {
            "default": SQLAlchemyJobStore(url=db_url, tablename="apscheduler_jobs"),
        }

        self.scheduler = AsyncIOScheduler(jobstores=jobstores)
        self._is_running = False

    def start(self):
        """Starts the persistent async scheduler."""
        if not self._is_running:
            self.scheduler.start()
            self._is_running = True
            logger.info("📅 Persistent callback scheduler started with SQLite jobstore.")

    def shutdown(self):
        """Shuts down the scheduler cleanly."""
        if self._is_running:
            self.scheduler.shutdown(wait=False)
            self._is_running = False
            logger.info("📅 Callback scheduler stopped.")

    def add_callback_job(self, target_phone: str, run_date: datetime, notes: str) -> bool:
        """Schedules a callback event persisted in SQLite."""
        if not self._is_running:
            return False
        job_id = f"callback_{target_phone}_{int(run_date.timestamp())}"
        
        self.scheduler.add_job(
            func=_execute_callback_job,
            trigger="date",
            run_date=run_date,
            args=[target_phone, notes],
            id=job_id,
            replace_existing=True,
            misfire_grace_time=3600,
        )
        logger.info(f"✅ Persistent callback job scheduled for {run_date} to {mask_phone(target_phone)}")
        return True


# Global singleton instance
_scheduler_instance: Optional[CallbackScheduler] = None


def get_scheduler() -> CallbackScheduler:
    """Returns the shared callback scheduler singleton."""
    global _scheduler_instance
    if _scheduler_instance is None:
        _scheduler_instance = CallbackScheduler()
    return _scheduler_instance
