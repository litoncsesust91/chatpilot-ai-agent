from sqlalchemy.orm import Session

from app.models.workspace import Workspace
from app.services.platform_settings import platform_auto_ack_defaults


def auto_ack_preferences(workspace: Workspace, db: Session) -> dict[str, object]:
    defaults = platform_auto_ack_defaults(db)
    return {
        "auto_ack_use_defaults": all(
            value is None
            for value in (
                workspace.auto_ack_enabled,
                workspace.auto_ack_delay_seconds,
                workspace.auto_ack_message,
            )
        ),
        "auto_ack_enabled": (
            workspace.auto_ack_enabled
            if workspace.auto_ack_enabled is not None
            else defaults["auto_ack_enabled"]
        ),
        "auto_ack_delay_seconds": (
            workspace.auto_ack_delay_seconds
            if workspace.auto_ack_delay_seconds is not None
            else defaults["auto_ack_delay_seconds"]
        ),
        "auto_ack_message": workspace.auto_ack_message or defaults["auto_ack_message"],
    }
