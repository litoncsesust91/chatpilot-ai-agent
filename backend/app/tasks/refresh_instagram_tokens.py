from app.db import SessionLocal
from app.services.token_refresh import refresh_due_instagram_tokens


def main() -> int:
    try:
        with SessionLocal() as db:
            result = refresh_due_instagram_tokens(db)
    except Exception:
        print("Instagram token refresh task failed; check database and scheduler configuration.")
        return 1
    print(
        "Instagram token refresh: "
        f"{result['refreshed']} refreshed, "
        f"{result['reauth_required']} require reconnection, "
        f"{result['retryable_failures']} temporary failures, "
        f"{result['configuration_errors']} configuration errors."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
