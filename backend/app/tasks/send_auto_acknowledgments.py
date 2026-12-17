import asyncio
import logging
import time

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


def _cleanup_order_verification_challenges() -> None:
    from app.services.order_verification import cleanup_expired_order_verification_challenges

    with SessionLocal() as db:
        cleanup_expired_order_verification_challenges(db)


async def run_worker() -> None:
    logger.info("Automatic acknowledgment worker started")
    last_challenge_cleanup = 0.0
    while True:
        job_id = None
        try:
            if time.monotonic() - last_challenge_cleanup >= 3600:
                await asyncio.to_thread(_cleanup_order_verification_challenges)
                last_challenge_cleanup = time.monotonic()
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
