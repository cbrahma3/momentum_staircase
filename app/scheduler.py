"""
Scheduler
=========
Starts a background APScheduler.
Engine runs every 3 minutes, aligned to market candle closes:
  09:18, 09:21, 09:24, ... , 15:30
"""
from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger
from loguru import logger
import pytz

from app.config import Config

_scheduler = None


def start_scheduler(app):
    global _scheduler

    if _scheduler and _scheduler.running:
        return

    _scheduler = BackgroundScheduler(timezone=pytz.timezone(Config.TIMEZONE))

    # Engine tick: every 3 minutes during market hours (0,3,6,...,57 minutes)
    # Cron: every minute that is divisible by 3
    from app.strategy.engine import run_engine_tick

    _scheduler.add_job(
        func=lambda: run_engine_tick(app),
        trigger=CronTrigger(
            minute="18,21,24,27,30,33,36,39,42,45,48,51,54,57,0,3,6,9,12,15",
            hour="9,10,11,12,13,14,15",
            day_of_week="mon-fri",
            timezone=pytz.timezone(Config.TIMEZONE),
        ),
        id="engine_tick",
        name="Momentum Staircase Engine",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
        misfire_grace_time=30,
    )

    # Token refresh: try to re-authenticate every 5 hours
    from app.broker import connect

    _scheduler.add_job(
        func=connect,
        trigger=CronTrigger(hour="9,14", minute="0", day_of_week="mon-fri"),
        id="broker_reconnect",
        name="Broker Reconnect",
        replace_existing=True,
        max_instances=1,
    )

    _scheduler.start()
    logger.info("Scheduler started")


def stop_scheduler():
    global _scheduler
    if _scheduler and _scheduler.running:
        _scheduler.shutdown(wait=False)
        logger.info("Scheduler stopped")


def get_scheduler():
    return _scheduler
