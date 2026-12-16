import asyncio
import logging

from app.config import settings
from app.db import SessionLocal
from app.services.auto_acknowledgments import (
    claim_due_auto_acknowledgment,
    process_auto_acknowledgment,
)

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)


def _claim_job() -> str | None:
    with SessionLocal() as db:
        return claim_due_auto_acknowledgment(db)


def _process_job(job_id: str) -> None:
    with SessionLocal() as db:
        process_auto_acknowledgment(db, job_id)


async def run_worker() -> None:
    logger.info("Automatic acknowledgment worker started")
    while True:
        job_id = None
        try:
            job_id = await asyncio.to_thread(_claim_job)
            if job_id is None:
                await asyncio.sleep(settings.auto_ack_poll_seconds)
                continue
            await asyncio.to_thread(_process_job, job_id)
        except asyncio.CancelledError:
            raise
        except Exception as error:
            logger.error(
                "Automatic acknowledgment worker iteration failed",
                extra={"job_id": job_id, "error_type": type(error).__name__},
            )
            if job_id is None:
                await asyncio.sleep(settings.auto_ack_poll_seconds)


def main() -> None:
    asyncio.run(run_worker())


if __name__ == "__main__":
    main()
