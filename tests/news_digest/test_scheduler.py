from app.news_digest.models import NewsDigestSettings, ScheduleConfig
from app.news_digest.scheduler import start_scheduler, stop_scheduler


def test_start_scheduler_disabled_returns_none():
    settings = NewsDigestSettings(enabled=False)
    assert start_scheduler(settings) is None


def test_start_scheduler_registers_jobs_per_time():
    settings = NewsDigestSettings(
        enabled=True,
        timezone="Asia/Shanghai",
        schedule=ScheduleConfig(weekdays=[1, 2, 3, 4, 5], times=["09:00", "18:00"]),
    )
    sched = start_scheduler(settings)
    assert sched is not None
    try:
        assert len(sched.get_jobs()) == 2
    finally:
        stop_scheduler(sched)
