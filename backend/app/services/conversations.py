from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.models.conversation import Conversation
from app.services.tenancy import workspace_conversation_query


def get_conversation(db: Session, workspace_id: str, conversation_id: str) -> Conversation:
    conversation = db.scalar(
        select(Conversation)
        .options(
            selectinload(Conversation.messages),
            selectinload(Conversation.channel_account),
        )
        .where(Conversation.id == conversation_id)
        .where(
            Conversation.id.in_(
                workspace_conversation_query(workspace_id).with_only_columns(Conversation.id)
            )
        )
    )
    if conversation is None:
        raise HTTPException(
            status_code=404,
            detail={"code": "conversation_not_found", "message": "Conversation not found."},
        )
    return conversation


def ensure_open(conversation: Conversation) -> None:
    if conversation.status != "open":
        raise HTTPException(
            status_code=409,
            detail={"code": "conversation_closed", "message": "This conversation is closed."},
        )


def get_open_conversation_for_update(
    db: Session, workspace_id: str, conversation_id: str
) -> Conversation:
    conversation = db.scalar(
        workspace_conversation_query(workspace_id)
        .where(Conversation.id == conversation_id)
        .with_for_update()
    )
    if conversation is None:
        raise HTTPException(
            status_code=404,
            detail={"code": "conversation_not_found", "message": "Conversation not found."},
        )
    ensure_open(conversation)
    return conversation
