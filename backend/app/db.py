from collections.abc import Generator
from os import environ
from pathlib import Path

from dotenv import dotenv_values
from sqlalchemy import create_engine, event
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

project_env = dotenv_values(Path(__file__).resolve().parents[2] / ".env")


def normalize_database_url(value: str) -> str:
    """Use the installed Psycopg 3 driver for common managed-Postgres URL schemes."""
    if value.startswith("postgres://"):
        return value.replace("postgres://", "postgresql+psycopg://", 1)
    if value.startswith("postgresql://"):
        return value.replace("postgresql://", "postgresql+psycopg://", 1)
    return value


database_url = normalize_database_url(
    environ.get("DATABASE_URL") or project_env.get("DATABASE_URL") or "sqlite:///./inboxpilot.db"
)


class Base(DeclarativeBase):
    pass


connect_args = (
    {"check_same_thread": False} if database_url.startswith("sqlite") else {"connect_timeout": 10}
)
engine = create_engine(database_url, connect_args=connect_args, pool_pre_ping=True)
if database_url.startswith("sqlite"):

    @event.listens_for(engine, "connect")
    def enable_sqlite_foreign_keys(connection, _record) -> None:  # type: ignore[no-untyped-def]
        cursor = connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()


SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


def get_db() -> Generator[Session, None, None]:
    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()
