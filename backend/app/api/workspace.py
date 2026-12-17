from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import update
from sqlalchemy.orm import Session

from app.api.dependencies import CurrentWorkspace, get_current_context, require_owner
from app.db import get_db
from app.models.auto_acknowledgment import AutoAcknowledgment
from app.schemas.workspace import WorkspaceUpdate
from app.services.platform_settings import platform_auto_ack_defaults
from app.services.workspace_preferences import auto_ack_preferences

router = APIRouter(prefix="/api/workspace", tags=["workspace"])


@router.get("")
def read_workspace(
    context: CurrentWorkspace = Depends(get_current_context), db: Session = Depends(get_db)
) -> dict[str, object]:
    return _workspace_payload(context, db)


def _workspace_payload(context: CurrentWorkspace, db: Session) -> dict[str, object]:
    workspace = context.workspace
    return {
        "id": context.workspace.id,
        "name": context.workspace.name,
        "role": context.membership.role,
        "order_verification_method": workspace.order_verification_method,
        "plan": context.plan,
        "tone_preset": _effective_tone(context.workspace.tone_preset, context.plan),
        **auto_ack_preferences(workspace, db),
    }


@router.patch("")
def update_workspace(
    payload: WorkspaceUpdate,
    context: CurrentWorkspace = Depends(require_owner),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    if payload.name is not None:
        context.workspace.name = payload.name.strip()
    if payload.tone_preset is not None:
        if context.plan != "pro" and payload.tone_preset != "professional":
            raise HTTPException(
                status_code=402,
                detail={
                    "code": "tone_presets_pro_only",
                    "message": "Tone presets are available on the Pro plan.",
                },
            )
        context.workspace.tone_preset = payload.tone_preset
    if payload.order_verification_method is not None:
        context.workspace.order_verification_method = payload.order_verification_method
    auto_ack_fields = {
        "auto_ack_use_defaults",
        "auto_ack_enabled",
        "auto_ack_delay_seconds",
        "auto_ack_message",
    }
    if payload.model_fields_set & auto_ack_fields:
        if payload.auto_ack_use_defaults is True:
            context.workspace.auto_ack_enabled = None
            context.workspace.auto_ack_delay_seconds = None
            context.workspace.auto_ack_message = None
        elif (
            payload.auto_ack_use_defaults is False
            and payload.auto_ack_enabled is not None
            and payload.auto_ack_delay_seconds is not None
            and payload.auto_ack_message is not None
        ):
            context.workspace.auto_ack_enabled = payload.auto_ack_enabled
            context.workspace.auto_ack_delay_seconds = payload.auto_ack_delay_seconds
            context.workspace.auto_ack_message = payload.auto_ack_message
        else:
            raise HTTPException(
                status_code=422,
                detail={
                    "code": "invalid_auto_ack_settings",
                    "message": "Choose platform defaults or provide all acknowledgment settings.",
                },
            )
        effective_enabled = (
            context.workspace.auto_ack_enabled
            if context.workspace.auto_ack_enabled is not None
            else platform_auto_ack_defaults(db)["auto_ack_enabled"]
        )
        if not effective_enabled:
            db.execute(
                update(AutoAcknowledgment)
                .where(
                    AutoAcknowledgment.workspace_id == context.workspace.id,
                    AutoAcknowledgment.status == "pending",
                )
                .values(status="skipped")
            )
    db.commit()
    return _workspace_payload(context, db)


def _effective_tone(tone_preset: str, plan: str) -> str:
    return tone_preset if plan == "pro" else "professional"
