from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.api.dependencies import CurrentWorkspace, get_current_context, require_owner
from app.db import get_db
from app.services.usage import usage_summary
from app.services.usage_billing import billing_preview, parse_period, workspace_plan_for_period

router = APIRouter(prefix="/api/usage", tags=["usage"])


@router.get("")
def get_usage(
    context: CurrentWorkspace = Depends(get_current_context), db: Session = Depends(get_db)
) -> dict[str, object]:
    return usage_summary(db, context.workspace.id, context.plan)


@router.get("/billing")
def get_billing_preview(
    period: str | None = Query(default=None, pattern=r"^\d{4}-(0[1-9]|1[0-2])$"),
    context: CurrentWorkspace = Depends(require_owner),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    try:
        plan = workspace_plan_for_period(db, context.workspace.id, parse_period(period)[0])
        return billing_preview(db, context.workspace.id, plan, period)
    except ValueError as error:
        raise HTTPException(
            status_code=422,
            detail={"code": "invalid_period", "message": "Choose a valid month."},
        ) from error
