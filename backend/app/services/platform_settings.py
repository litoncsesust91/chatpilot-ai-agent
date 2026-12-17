from datetime import UTC, datetime
from typing import TypedDict

from sqlalchemy.dialects.postgresql import insert as postgres_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm import Session

from app.config import settings
from app.models.platform_settings import PlatformAutoAckSettings


class AutoAckDefaults(TypedDict):
    auto_ack_enabled: bool
    auto_ack_delay_seconds: int
    auto_ack_message: str


def platform_auto_ack_defaults(db: Session) -> AutoAckDefaults:
    record = db.get(PlatformAutoAckSettings, 1)
    if record is not None:
        return {
            "auto_ack_enabled": record.auto_ack_enabled,
            "auto_ack_delay_seconds": record.auto_ack_delay_seconds,
            "auto_ack_message": record.auto_ack_message,
        }
    return {
        "auto_ack_enabled": settings.auto_ack_default_enabled,
        "auto_ack_delay_seconds": settings.auto_ack_default_delay_seconds,
        "auto_ack_message": settings.auto_ack_default_message,
    }


def save_platform_auto_ack_defaults(
    db: Session,
    *,
    user_id: str,
    auto_ack_enabled: bool,
    auto_ack_delay_seconds: int,
    auto_ack_message: str,
) -> AutoAckDefaults:
    values = {
        "id": 1,
        "auto_ack_enabled": auto_ack_enabled,
        "auto_ack_delay_seconds": auto_ack_delay_seconds,
        "auto_ack_message": auto_ack_message,
        "updated_by_user_id": user_id,
        "updated_at": datetime.now(UTC),
    }
    dialect = db.get_bind().dialect.name
    update_values = {key: value for key, value in values.items() if key != "id"}
    if dialect == "sqlite":
        db.execute(
            sqlite_insert(PlatformAutoAckSettings)
            .values(**values)
            .on_conflict_do_update(
                index_elements=[PlatformAutoAckSettings.id], set_=update_values
            )
        )
    elif dialect == "postgresql":
        db.execute(
            postgres_insert(PlatformAutoAckSettings)
            .values(**values)
            .on_conflict_do_update(
                index_elements=[PlatformAutoAckSettings.id], set_=update_values
            )
        )
    else:
        raise RuntimeError("Platform settings require PostgreSQL or SQLite.")
    db.commit()
    db.expire_all()
    return platform_auto_ack_defaults(db)
