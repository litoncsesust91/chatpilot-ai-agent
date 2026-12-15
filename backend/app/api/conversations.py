import time

from fastapi import APIRouter, Depends, Header, HTTPException, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.dependencies import CurrentWorkspace, get_current_context
from app.config import settings
from app.db import get_db
from app.models.ai_run import AiRun
from app.models.conversation import Conversation, Message
from app.schemas.conversation import (
    ConversationCreate,
    ConversationDetail,
    ConversationPage,
    ConversationSummary,
    ConversationUpdate,
    DraftResultResponse,
    HumanMessageCreate,
    MessageResponse,
)
from app.services.agent import draft_reply
from app.services.agent_provider import (
    AIProviderError,
    FakeLLM,
    LLMProvider,
    OpenAICompatibleProvider,
)
from app.services.conversations import (
    get_conversation,
    get_open_conversation_for_update,
    latest_message,
)
from app.services.email_delivery import deliver_email_message
from app.services.faq_search import search_faqs
from app.services.tenancy import workspace_conversation_query, workspace_message_query
from app.services.usage import finalize_draft, reserve_draft

router = APIRouter(prefix="/api/conversations", tags=["conversations"])


@router.get("", response_model=ConversationPage)
def list_conversations(
    status: str | None = Query(default=None, pattern="^(open|closed)$"),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=25, ge=1, le=100),
    context: CurrentWorkspace = Depends(get_current_context),
    db: Session = Depends(get_db),
) -> ConversationPage:
    filters = []
    if status:
        filters.append(Conversation.status == status)
    base = workspace_conversation_query(context.workspace.id)
    total = int(
        db.scalar(
            select(func.count())
            .select_from(Conversation)
            .where(Conversation.id.in_(base.with_only_columns(Conversation.id)), *filters)
        )
        or 0
    )
    rows = db.scalars(
        base.where(*filters)
        .order_by(Conversation.updated_at.desc(), Conversation.id)
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).all()
    items = [
        ConversationSummary(
            id=row.id,
            customer_name=row.customer_name,
            subject=row.subject,
            status=row.status,
            channel=row.channel,
            created_at=row.created_at,
            latest_message=latest_message(db, row.id, context.workspace.id),
        )
        for row in rows
    ]
    return ConversationPage(items=items, total=total, page=page, page_size=page_size)


@router.post("", response_model=ConversationDetail, status_code=201)
def create_simulated_conversation(
    payload: ConversationCreate,
    context: CurrentWorkspace = Depends(get_current_context),
    db: Session = Depends(get_db),
) -> Conversation:
    conversation = Conversation(
        workspace_id=context.workspace.id,
        customer_name=payload.customer_name.strip(),
        subject=payload.subject.strip(),
        status="open",
    )
    db.add(conversation)
    db.flush()
    db.add(
        Message(
            conversation_id=conversation.id,
            workspace_id=context.workspace.id,
            role="customer",
            content=payload.first_message.strip(),
            status="sent",
        )
    )
    db.commit()
    return get_conversation(db, context.workspace.id, conversation.id)


@router.get("/{conversation_id}", response_model=ConversationDetail)
def read_conversation(
    conversation_id: str,
    context: CurrentWorkspace = Depends(get_current_context),
    db: Session = Depends(get_db),
) -> Conversation:
    return get_conversation(db, context.workspace.id, conversation_id)


@router.patch("/{conversation_id}", response_model=ConversationDetail)
def update_conversation(
    conversation_id: str,
    payload: ConversationUpdate,
    context: CurrentWorkspace = Depends(get_current_context),
    db: Session = Depends(get_db),
) -> Conversation:
    conversation = get_conversation(db, context.workspace.id, conversation_id)
    if conversation.status == "closed" and payload.status == "open":
        raise HTTPException(
            status_code=409,
            detail={
                "code": "invalid_state_transition",
                "message": "Closed conversations cannot be reopened in v1.",
            },
        )
    if conversation.status == "open" and payload.status == "closed":
        conversation = get_open_conversation_for_update(db, context.workspace.id, conversation_id)
    conversation.status = payload.status
    db.commit()
    return get_conversation(db, context.workspace.id, conversation_id)


@router.post("/{conversation_id}/messages", response_model=MessageResponse, status_code=201)
def add_human_message(
    conversation_id: str,
    payload: HumanMessageCreate,
    context: CurrentWorkspace = Depends(get_current_context),
    db: Session = Depends(get_db),
) -> Message:
    conversation = get_open_conversation_for_update(db, context.workspace.id, conversation_id)
    message = Message(
        conversation_id=conversation.id,
        workspace_id=context.workspace.id,
        role="human",
        content=payload.content.strip(),
        status="queued" if conversation.channel == "email" else "sent",
    )
    db.add(message)
    db.flush()
    if conversation.channel == "email":
        return deliver_email_message(db, message.id, context.workspace.id)
    db.commit()
    db.refresh(message)
    return message


@router.post("/{conversation_id}/draft", response_model=DraftResultResponse)
def create_draft(
    conversation_id: str,
    idempotency_key: str = Header(alias="Idempotency-Key", min_length=16, max_length=128),
    context: CurrentWorkspace = Depends(get_current_context),
    db: Session = Depends(get_db),
) -> DraftResultResponse:
    conversation = get_open_conversation_for_update(db, context.workspace.id, conversation_id)
    history = list(conversation.messages)
    provider: LLMProvider
    if settings.ai_enabled:
        provider = OpenAICompatibleProvider()
    elif settings.app_env in {"development", "test"}:
        provider = FakeLLM()
    else:
        raise HTTPException(
            status_code=503,
            detail={"code": "ai_disabled", "message": "AI drafting is not configured."},
        )
    run, repeated = reserve_draft(
        db, context.workspace.id, conversation.id, context.plan, provider.model, idempotency_key
    )
    if repeated:
        return _existing_draft_response(db, context.workspace.id, run)

    started = time.monotonic()
    try:
        result = draft_reply(
            conversation,
            history,
            provider,
            lambda query: search_faqs(db, context.workspace.id, query),
            settings.ai_max_steps,
            settings.ai_run_timeout_seconds,
            context.workspace.tone_preset if context.plan == "pro" else "professional",
        )
    except AIProviderError as error:
        finalize_draft(
            db,
            run.id,
            context.workspace.id,
            {"prompt_tokens": None, "completion_tokens": None},
            int((time.monotonic() - started) * 1000),
            error_code=error.code,
        )
        raise HTTPException(
            status_code=503,
            detail={
                "code": error.code,
                "message": (
                    "The AI provider is temporarily unavailable. Retry with a new idempotency key."
                ),
            },
            headers={"Retry-After": "2"} if error.retryable else None,
        ) from error
    except Exception as error:
        finalize_draft(
            db,
            run.id,
            context.workspace.id,
            {"prompt_tokens": None, "completion_tokens": None},
            int((time.monotonic() - started) * 1000),
            error_code="agent_failed",
        )
        raise HTTPException(
            status_code=500,
            detail={
                "code": "agent_failed",
                "message": "The agent could not prepare a reply. Try again.",
            },
        ) from error

    cost = _calculate_cost(result.prompt_tokens, result.completion_tokens)
    run, message = finalize_draft(
        db,
        run.id,
        context.workspace.id,
        {
            "reply": result.reply,
            "citations": [{"faq_id": faq.id, "question": faq.question} for faq in result.citations],
            "escalated": result.escalated,
            "reason": result.reason,
            "prompt_tokens": result.prompt_tokens,
            "completion_tokens": result.completion_tokens,
        },
        int((time.monotonic() - started) * 1000),
        cost_usd=cost,
    )
    return DraftResultResponse(
        ai_run_id=run.id,
        status=run.status,
        escalated=run.status == "escalated",
        reason=_public_reason(run.error_code),
        draft=MessageResponse.model_validate(message) if message else None,
    )


def _existing_draft_response(db: Session, workspace_id: str, run: AiRun) -> DraftResultResponse:
    if run.status == "running":
        raise HTTPException(
            status_code=409,
            detail={
                "code": "draft_in_progress",
                "message": "This draft request is still running. Retry the same request shortly.",
            },
            headers={"Retry-After": "2"},
        )
    if run.status == "failed":
        raise HTTPException(
            status_code=503,
            detail={
                "code": run.error_code or "agent_failed",
                "message": "This draft attempt failed. Start a new attempt to retry.",
            },
        )
    if run.status == "escalated":
        return DraftResultResponse(
            ai_run_id=run.id,
            status=run.status,
            escalated=True,
            reason=_public_reason(run.error_code),
        )
    message = db.scalar(workspace_message_query(workspace_id).where(Message.ai_run_id == run.id))
    if message is None:
        raise HTTPException(
            status_code=409,
            detail={
                "code": "draft_result_missing",
                "message": "The saved draft result is unavailable.",
            },
        )
    return DraftResultResponse(
        ai_run_id=run.id,
        status=run.status,
        escalated=False,
        draft=MessageResponse.model_validate(message),
    )


def _public_reason(code: str | None) -> str | None:
    reasons = {
        "insufficient_support": "The available support information does not cover this question.",
        "step_limit": "The agent could not verify an answer within its safety limits.",
        "empty_agent_response": "The agent did not return a usable answer.",
        "malformed_agent_response": "The agent returned an unreadable answer.",
        "invalid_agent_response": "The agent response did not meet the required format.",
        "ungrounded_agent_response": "The agent could not attach a verified source to its answer.",
        "invalid_citation": "The agent cited information that was not retrieved for this reply.",
        "conversation_closed": "This conversation was closed before the draft could be saved.",
    }
    return reasons.get(code or "insufficient_support", "The question needs a human review.")


def _calculate_cost(prompt_tokens: int | None, completion_tokens: int | None) -> float | None:
    if prompt_tokens is None or completion_tokens is None:
        return None
    if settings.ai_input_cost_per_million is None or settings.ai_output_cost_per_million is None:
        return None
    return (
        prompt_tokens * settings.ai_input_cost_per_million
        + completion_tokens * settings.ai_output_cost_per_million
    ) / 1_000_000
