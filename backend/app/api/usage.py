from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.api.dependencies import CurrentWorkspace, get_current_context
from app.db import get_db
from app.services.usage import usage_summary

router = APIRouter(prefix="/api/usage", tags=["usage"])


@router.get("")
def get_usage(
    context: CurrentWorkspace = Depends(get_current_context), db: Session = Depends(get_db)
) -> dict[str, object]:
    return usage_summary(db, context.workspace.id, context.plan)
