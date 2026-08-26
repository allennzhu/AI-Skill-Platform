from __future__ import annotations

import logging
import threading
from pathlib import Path

from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger

from app.news_digest.models import NewsDigestSettings
from app.news_digest.runner import run_digest

logger = logging.getLogger(__name__)

_WEEKDAY_MAP = {
    1: "mon",
    2: "tue",
    3: "wed",
    4: "thu",
    5: "fri",
    6: "sat",
    7: "sun",
}

_job_lock = threading.Lock()
_STATE_PATH = Path(__file__).resolve().parents[2] / ".news_digest_state.json"


def _parse_hhmm(value: str) -> tuple[int, int]:
    hour_s, minute_s = value.split(":", 1)
    return int(hour_s), int(minute_s)


def _day_of_week(weekdays: list[int]) -> str:
    names = [_WEEKDAY_MAP[d] for d in weekdays if d in _WEEKDAY_MAP]
    if not names:
        names = ["mon", "tue", "wed", "thu", "fri"]
    return ",".join(names)


def _job(settings: NewsDigestSettings, slot: str) -> None:
    if not _job_lock.acquire(blocking=False):
        logger.warning("news digest job skipped (already running)")
        return
    try:
        # optional de-dupe marker for this calendar slot
        key = f"{slot}"
        try:
            import json
            from datetime import datetime
            from zoneinfo import ZoneInfo

            now = datetime.now(tz=ZoneInfo(settings.timezone))
            marker = f"{now.date().isoformat()}T{slot}"
            state = {}
            if _STATE_PATH.is_file():
                state = json.loads(_STATE_PATH.read_text(encoding="utf-8") or "{}")
            if state.get(marker):
                logger.info("news digest already sent for %s", marker)
                return
            run_digest(settings=settings)
            state[marker] = True
            _STATE_PATH.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
        except Exception:
            logger.exception("news digest scheduled run failed for %s", key)
    finally:
        _job_lock.release()


def start_scheduler(settings: NewsDigestSettings) -> BackgroundScheduler | None:
    if not settings.enabled:
        return None
    scheduler = BackgroundScheduler(timezone=settings.timezone)
    dow = _day_of_week(settings.schedule.weekdays)
    for time_str in settings.schedule.times:
        hour, minute = _parse_hhmm(time_str)
        trigger = CronTrigger(
            day_of_week=dow,
            hour=hour,
            minute=minute,
            timezone=settings.timezone,
        )
        scheduler.add_job(
            _job,
            trigger=trigger,
            args=[settings, time_str],
            id=f"news_digest_{time_str}",
            replace_existing=True,
            max_instances=1,
            coalesce=True,
        )
    scheduler.start()
    logger.info(
        "news digest scheduler started times=%s weekdays=%s",
        settings.schedule.times,
        settings.schedule.weekdays,
    )
    return scheduler


def stop_scheduler(scheduler: BackgroundScheduler | None) -> None:
    if scheduler is None:
        return
    scheduler.shutdown(wait=False)
