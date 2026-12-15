import json
import logging
import time
from datetime import UTC, datetime

_logger = logging.getLogger("chatpilot.request")
_logger.setLevel(logging.INFO)
_logger.propagate = False
if not _logger.handlers:
    handler = logging.StreamHandler()
    handler.setFormatter(logging.Formatter("%(message)s"))
    _logger.addHandler(handler)


def start_request_timer() -> float:
    return time.perf_counter()


def log_request(
    request_id: str,
    method: str,
    path: str,
    status_code: int,
    started_at: float,
) -> None:
    """Write one JSON request event without request content, headers, or query values."""
    _logger.info(
        json.dumps(
            {
                "timestamp": datetime.now(UTC).isoformat(),
                "event": "http_request",
                "request_id": request_id,
                "method": method,
                "path": path,
                "status_code": status_code,
                "duration_ms": round((time.perf_counter() - started_at) * 1000),
            },
            separators=(",", ":"),
        )
    )
