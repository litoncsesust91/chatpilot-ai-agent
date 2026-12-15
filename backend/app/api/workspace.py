from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.api.dependencies import CurrentWorkspace, get_current_context, require_owner
from app.db import get_db
from app.schemas.workspace import WorkspaceUpdate

router = APIRouter(prefix="/api/workspace", tags=["workspace"])


@router.get("")
def read_workspace(context: CurrentWorkspace = Depends(get_current_context)) -> dict[str, str]:
    return {
        "id": context.workspace.id,
        "name": context.workspace.name,
        "role": context.membership.role,
        "plan": context.plan,
        "tone_preset": _effective_tone(context.workspace.tone_preset, context.plan),
    }


@router.patch("")
def update_workspace(
    payload: WorkspaceUpdate,
    context: CurrentWorkspace = Depends(require_owner),
    db: Session = Depends(get_db),
) -> dict[str, str]:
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
    db.commit()
    return {
        "id": context.workspace.id,
        "name": context.workspace.name,
        "role": context.membership.role,
        "plan": context.plan,
        "tone_preset": _effective_tone(context.workspace.tone_preset, context.plan),
    }


def _effective_tone(tone_preset: str, plan: str) -> str:
    return tone_preset if plan == "pro" else "professional"
