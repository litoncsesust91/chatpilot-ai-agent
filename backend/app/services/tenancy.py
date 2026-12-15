from sqlalchemy import Select, select
from sqlalchemy.orm import Session

from app.models.conversation import Conversation, Message
from app.models.faq import FAQ
from app.models.membership import Membership
from app.models.workspace import Workspace


def workspace_faq_query(workspace_id: str) -> Select[FAQ]:
    return select(FAQ).where(FAQ.workspace_id == workspace_id)


def workspace_conversation_query(workspace_id: str) -> Select[Conversation]:
    return select(Conversation).where(Conversation.workspace_id == workspace_id)


def workspace_message_query(workspace_id: str) -> Select[Message]:
    return select(Message).where(Message.workspace_id == workspace_id)


def can_access_workspace(db: Session, user_id: str, workspace_id: str) -> bool:
    return (
        db.scalar(
            select(Membership.id).where(
                Membership.user_id == user_id, Membership.workspace_id == workspace_id
            )
        )
        is not None
    )


def workspace_by_id(db: Session, workspace_id: str) -> Workspace | None:
    return db.get(Workspace, workspace_id)
