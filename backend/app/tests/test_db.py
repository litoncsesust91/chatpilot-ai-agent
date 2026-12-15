from app.db import normalize_database_url


def test_normalize_managed_postgres_urls_for_psycopg_three() -> None:
    assert (
        normalize_database_url("postgres://user:pass@db.example/chatpilot")
        == "postgresql+psycopg://user:pass@db.example/chatpilot"
    )
    assert (
        normalize_database_url("postgresql://user:pass@db.example/chatpilot")
        == "postgresql+psycopg://user:pass@db.example/chatpilot"
    )


def test_normalize_database_url_preserves_explicit_driver_and_sqlite() -> None:
    postgres_url = "postgresql+psycopg://user:pass@db.example/chatpilot"
    sqlite_url = "sqlite:///./chatpilot.db"

    assert normalize_database_url(postgres_url) == postgres_url
    assert normalize_database_url(sqlite_url) == sqlite_url
