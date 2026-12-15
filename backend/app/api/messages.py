from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.api.dependencies import CurrentWorkspace, get_current_context
from app.db import get_db
from app.models.conversation import Message
from app.schemas.conversation import DraftFeedback, DraftUpdate, MessageResponse
from app.services.conversations import get_open_conversation_for_update
from app.services.email_delivery import deliver_email_message
from app.services.tenancy import workspace_message_query

router = APIRouter(prefix="/api/messages", tags=["messages"])


@router.patch("/{message_id}", response_model=MessageResponse)
def edit_draft(
    message_id: str,
    payload: DraftUpdate,
    context: CurrentWorkspace = Depends(get_current_context),
    db: Session = Depends(get_db),
) -> Message:
    message = db.scalar(
        workspace_message_query(context.workspace.id)
        .where(Message.id == message_id)
        .with_for_update()
    )
    if message is None:
        raise HTTPException(
            status_code=404, detail={"code": "message_not_found", "message": "Message not found."}
        )
    if message.role != "agent" or message.status not in {"draft", "queued"}:
        raise HTTPException(
            status_code=409,
            detail={
                "code": "invalid_message_state",
                "message": "Only an unsent AI draft can be edited.",
            },
        )
    message.content = payload.content.strip()
    db.commit()
    db.refresh(message)
    return message


@router.post("/{message_id}/send", response_model=MessageResponse)
def send_simulated_draft(
    message_id: str,
    context: CurrentWorkspace = Depends(get_current_context),
    db: Session = Depends(get_db),
) -> Message:
    message = db.scalar(
        workspace_message_query(context.workspace.id)
        .where(Message.id == message_id)
        .with_for_update()
    )
    if message is None:
        raise HTTPException(
            status_code=404, detail={"code": "message_not_found", "message": "Message not found."}
        )
    if message.role != "agent" or message.status != "draft":
        raise HTTPException(
            status_code=409,
            detail={
                "code": "invalid_message_state",
                "message": "This message is not an unsent AI reply.",
            },
        )
    get_open_conversation_for_update(db, context.workspace.id, message.conversation_id)
    return deliver_email_message(db, message.id, context.workspace.id)


@router.post("/{message_id}/retry-delivery", response_model=MessageResponse)
def retry_queued_delivery(
    message_id: str,
    context: CurrentWorkspace = Depends(get_current_context),
    db: Session = Depends(get_db),
) -> Message:
    message = db.scalar(
        workspace_message_query(context.workspace.id)
        .where(Message.id == message_id)
        .with_for_update()
    )
    if message is None:
        raise HTTPException(
            status_code=404, detail={"code": "message_not_found", "message": "Message not found."}
        )
    if message.role not in {"agent", "human"} or message.status != "queued":
        raise HTTPException(
            status_code=409,
            detail={"code": "invalid_message_state", "message": "This reply is not queued."},
        )
    return deliver_email_message(db, message.id, context.workspace.id)


@router.post("/{message_id}/feedback", status_code=204)
def rate_draft(
    message_id: str,
    payload: DraftFeedback,
    context: CurrentWorkspace = Depends(get_current_context),
    db: Session = Depends(get_db),
) -> None:
    message = db.scalar(
        workspace_message_query(context.workspace.id)
        .where(Message.id == message_id)
        .with_for_update()
    )
    if message is None:
        raise HTTPException(
            status_code=404, detail={"code": "message_not_found", "message": "Message not found."}
        )
    if message.role != "agent":
        raise HTTPException(
            status_code=409,
            detail={
                "code": "not_an_ai_draft",
                "message": "Feedback is available only for AI drafts.",
            },
        )
    message.feedback = payload.value
    db.commit()


@router.get("/{message_id}", response_model=MessageResponse)
def read_message(
    message_id: str,
    context: CurrentWorkspace = Depends(get_current_context),
    db: Session = Depends(get_db),
) -> Message:
    message = db.scalar(
        workspace_message_query(context.workspace.id).where(Message.id == message_id)
    )
    if message is None:
        raise HTTPException(
            status_code=404, detail={"code": "message_not_found", "message": "Message not found."}
        )
    return message
