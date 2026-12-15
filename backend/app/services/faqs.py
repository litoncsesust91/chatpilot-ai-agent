from fastapi import HTTPException
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.models.faq import FAQ
from app.models.workspace import Workspace
from app.services.tenancy import workspace_faq_query

FREE_FAQ_LIMIT = 25


def get_faq(db: Session, workspace_id: str, faq_id: str) -> FAQ:
    faq = db.scalar(workspace_faq_query(workspace_id).where(FAQ.id == faq_id))
    if faq is None:
        raise HTTPException(
            status_code=404, detail={"code": "faq_not_found", "message": "FAQ not found."}
        )
    return faq


def count_faqs(db: Session, workspace_id: str) -> int:
    return int(
        db.scalar(select(func.count()).select_from(FAQ).where(FAQ.workspace_id == workspace_id))
        or 0
    )


def create_faq_record(
    db: Session, workspace_id: str, plan: str, question: str, answer: str, tags: list[str]
) -> FAQ:
    if db.bind is not None and db.bind.dialect.name == "sqlite":
        db.commit()
        db.execute(text("BEGIN IMMEDIATE"))
    else:
        db.execute(
            select(Workspace.id).where(Workspace.id == workspace_id).with_for_update()
        ).scalar_one()
    if plan == "free" and count_faqs(db, workspace_id) >= FREE_FAQ_LIMIT:
        raise HTTPException(
            status_code=402,
            detail={
                "code": "faq_limit_reached",
                "message": "The Free plan includes 25 FAQs. Upgrade to add more.",
            },
        )
    faq = FAQ(workspace_id=workspace_id, question=question, answer=answer, tags=tags)
    db.add(faq)
    db.commit()
    db.refresh(faq)
    return faq
