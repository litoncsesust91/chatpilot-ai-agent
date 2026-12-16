from fastapi import APIRouter, Depends, HTTPException, Query, Response
from sqlalchemy.orm import Session

from app.api.dependencies import CurrentWorkspace, get_current_context
from app.db import get_db
from app.models.faq import FAQ
from app.schemas.faq import FAQCreate, FAQPage, FAQResponse, FAQUpdate
from app.services.faqs import count_faqs, create_faq_record, get_faq
from app.services.tenancy import workspace_faq_query

router = APIRouter(prefix="/api/faqs", tags=["faqs"])


@router.get("", response_model=FAQPage)
def list_faqs(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=25, ge=1, le=100),
    context: CurrentWorkspace = Depends(get_current_context),
    db: Session = Depends(get_db),
) -> FAQPage:
    base = workspace_faq_query(context.workspace.id)
    total = count_faqs(db, context.workspace.id)
    rows = db.scalars(
        base.order_by(FAQ.created_at.desc(), FAQ.id).offset((page - 1) * page_size).limit(page_size)
    ).all()
    items = [FAQResponse.model_validate(row) for row in rows]
    return FAQPage(items=items, total=total, page=page, page_size=page_size)


@router.post("", response_model=FAQResponse, status_code=201)
def create_faq(
    payload: FAQCreate,
    context: CurrentWorkspace = Depends(get_current_context),
    db: Session = Depends(get_db),
) -> FAQ:
    return create_faq_record(
        db,
        context.workspace.id,
        context.plan,
        payload.question.strip(),
        payload.answer.strip(),
        _normalize_tags(payload.tags),
    )


@router.get("/{faq_id}", response_model=FAQResponse)
def read_faq(
    faq_id: str,
    context: CurrentWorkspace = Depends(get_current_context),
    db: Session = Depends(get_db),
) -> FAQ:
    return get_faq(db, context.workspace.id, faq_id)


@router.patch("/{faq_id}", response_model=FAQResponse)
def update_faq(
    faq_id: str,
    payload: FAQUpdate,
    context: CurrentWorkspace = Depends(get_current_context),
    db: Session = Depends(get_db),
) -> FAQ:
    faq = get_faq(db, context.workspace.id, faq_id)
    changes = payload.model_dump(exclude_unset=True)
    if not changes:
        raise HTTPException(
            status_code=422,
            detail={"code": "empty_update", "message": "Provide at least one field to update."},
        )
    for field, value in changes.items():
        setattr(
            faq,
            field,
            _normalize_tags(value)
            if field == "tags" and value is not None
            else value.strip()
            if isinstance(value, str)
            else value,
        )
    db.commit()
    db.refresh(faq)
    return faq


@router.delete("/{faq_id}", status_code=204)
def delete_faq(
    faq_id: str,
    context: CurrentWorkspace = Depends(get_current_context),
    db: Session = Depends(get_db),
) -> Response:
    faq = get_faq(db, context.workspace.id, faq_id)
    db.delete(faq)
    db.commit()
    return Response(status_code=204)


def _normalize_tags(tags: list[str]) -> list[str]:
    normalized = list(dict.fromkeys(tag.strip().casefold() for tag in tags if tag.strip()))
    if any(len(tag) > 40 for tag in normalized):
        raise HTTPException(
            status_code=422,
            detail={"code": "tag_too_long", "message": "Tags must be 40 characters or fewer."},
        )
    return normalized
