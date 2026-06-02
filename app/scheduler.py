import logging
import time

from app.config import settings
from app.db.session import SessionLocal
from app.services import SchedulerService

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger("scheduler")


def run_scheduler() -> None:
    logger.info("Scheduler started, poll interval=%ss", settings.scheduler_poll_interval_seconds)
    while True:
        db = SessionLocal()
        try:
            stats = SchedulerService.tick(db)
            if any(stats.values()):
                logger.info("Scheduler tick: %s", stats)
        except Exception:
            logger.exception("Scheduler tick failed")
            db.rollback()
        finally:
            db.close()
        time.sleep(settings.scheduler_poll_interval_seconds)


if __name__ == "__main__":
    run_scheduler()
