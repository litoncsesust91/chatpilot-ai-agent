from app.config import settings
from app.models.workspace import Workspace


def auto_ack_preferences(workspace: Workspace) -> dict[str, object]:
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
            else settings.auto_ack_default_enabled
        ),
        "auto_ack_delay_seconds": (
            workspace.auto_ack_delay_seconds
            if workspace.auto_ack_delay_seconds is not None
            else settings.auto_ack_default_delay_seconds
        ),
        "auto_ack_message": workspace.auto_ack_message or settings.auto_ack_default_message,
    }
