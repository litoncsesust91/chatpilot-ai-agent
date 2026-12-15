from datetime import UTC, datetime, timedelta

from fastapi import HTTPException
from sqlalchemy import case, func, select, text
from sqlalchemy.orm import Session

from app.models.ai_run import AiRun
from app.models.conversation import Conversation, Message
from app.models.subscription import Subscription
from app.models.usage import UsageCounter, UsageReservation
from app.models.workspace import Workspace

PLAN_DRAFT_LIMITS = {"free": 50, "pro": 2000}


def current_period_start(
    db: Session, workspace_id: str, plan: str, now: datetime | None = None
) -> datetime:
    current = now or datetime.now(UTC)
    subscription = db.scalar(select(Subscription).where(Subscription.workspace_id == workspace_id))
    if (
        plan == "pro"
        and subscription
        and subscription.current_period_start
        and subscription.current_period_end
    ):
        start = _as_utc(subscription.current_period_start)
        end = _as_utc(subscription.current_period_end)
        if start <= current < end:
            return start
    return datetime(current.year, current.month, 1, tzinfo=UTC)


def reserve_draft(
    db: Session,
    workspace_id: str,
    conversation_id: str,
    plan: str,
    model: str,
    idempotency_key: str,
) -> tuple[AiRun, bool]:
    _serialize_workspace_write(db, workspace_id)
    _recover_stale_reservations(db, workspace_id)
    existing = db.scalar(
        select(AiRun).where(
            AiRun.workspace_id == workspace_id, AiRun.idempotency_key == idempotency_key
        )
    )
    if existing:
        if existing.conversation_id != conversation_id:
            raise HTTPException(
                status_code=409,
                detail={
                    "code": "idempotency_key_reused",
                    "message": (
                        "This idempotency key was already used for a different conversation."
                    ),
                },
            )
        return existing, True

    period_start = current_period_start(db, workspace_id, plan)
    counter = db.scalar(
        select(UsageCounter)
        .where(UsageCounter.workspace_id == workspace_id, UsageCounter.period_start == period_start)
        .with_for_update()
    )
    if counter is None:
        counter = UsageCounter(
            workspace_id=workspace_id, period_start=period_start, drafts_used=0, drafts_reserved=0
        )
        db.add(counter)
        db.flush()
    limit = PLAN_DRAFT_LIMITS.get(plan, PLAN_DRAFT_LIMITS["free"])
    if counter.drafts_used + counter.drafts_reserved >= limit:
        db.rollback()
        raise HTTPException(
            status_code=402,
            detail={
                "code": "draft_limit_reached",
                "message": (
                    "Your monthly AI draft limit has been reached. Upgrade your plan to continue."
                ),
            },
        )

    counter.drafts_reserved += 1
    db.add(
        UsageReservation(
            workspace_id=workspace_id,
            period_start=period_start,
            idempotency_key=idempotency_key,
            state="reserved",
        )
    )
    run = AiRun(
        workspace_id=workspace_id,
        conversation_id=conversation_id,
        idempotency_key=idempotency_key,
        model=model,
        status="running",
    )
    db.add(run)
    db.commit()
    db.refresh(run)
    return run, False


def finalize_draft(
    db: Session,
    run_id: str,
    workspace_id: str,
    result: dict[str, object],
    elapsed_ms: int,
    error_code: str | None = None,
    cost_usd: float | None = None,
) -> tuple[AiRun, Message | None]:
    run = db.scalar(
        select(AiRun)
        .where(AiRun.id == run_id, AiRun.workspace_id == workspace_id)
        .with_for_update()
    )
    if run is None or run.status != "running":
        raise HTTPException(
            status_code=409,
            detail={
                "code": "draft_state_conflict",
                "message": "This draft request is no longer active.",
            },
        )
    reservation = db.scalar(
        select(UsageReservation)
        .where(
            UsageReservation.workspace_id == workspace_id,
            UsageReservation.idempotency_key == run.idempotency_key,
        )
        .with_for_update()
    )
    counter = db.scalar(
        select(UsageCounter)
        .where(
            UsageCounter.workspace_id == workspace_id,
            UsageCounter.period_start == (reservation.period_start if reservation else None),
        )
        .with_for_update()
    )
    if reservation is None or counter is None:
        db.rollback()
        raise HTTPException(
            status_code=500,
            detail={
                "code": "usage_reservation_missing",
                "message": "Draft usage could not be finalized.",
            },
        )

    run.prompt_tokens = _optional_int(result.get("prompt_tokens"))
    run.completion_tokens = _optional_int(result.get("completion_tokens"))
    run.latency_ms = max(0, elapsed_ms)
    run.cost_usd = cost_usd
    run.error_code = error_code
    message: Message | None = None
    escalated = bool(result.get("escalated"))
    reply = result.get("reply")
    conversation = db.scalar(
        select(Conversation)
        .where(Conversation.workspace_id == workspace_id, Conversation.id == run.conversation_id)
        .with_for_update()
    )
    if (
        not escalated
        and not error_code
        and conversation
        and conversation.status == "open"
        and isinstance(reply, str)
    ):
        citations = result.get("citations")
        message = Message(
            conversation_id=conversation.id,
            workspace_id=workspace_id,
            role="agent",
            content=reply,
            status="draft",
            ai_run_id=run.id,
            citations=citations if isinstance(citations, list) else [],
        )
        db.add(message)
        run.status = "completed"
        counter.drafts_used += 1
        reservation.state = "completed"
    else:
        run.status = "escalated" if escalated and not error_code else "failed"
        run.error_code = error_code or (
            "conversation_closed"
            if conversation and conversation.status != "open"
            else str(result.get("reason") or "insufficient_support")
        )
        reservation.state = "released"
    counter.drafts_reserved = max(0, counter.drafts_reserved - 1)
    reservation.finalized_at = datetime.now(UTC)
    db.commit()
    db.refresh(run)
    if message is not None:
        db.refresh(message)
    return run, message


def usage_summary(db: Session, workspace_id: str, plan: str) -> dict[str, object]:
    period_start = current_period_start(db, workspace_id, plan)
    counter = db.scalar(
        select(UsageCounter).where(
            UsageCounter.workspace_id == workspace_id, UsageCounter.period_start == period_start
        )
    )
    runs = db.scalars(
        select(AiRun)
        .where(AiRun.workspace_id == workspace_id, AiRun.created_at >= period_start)
        .order_by(AiRun.created_at.desc())
        .limit(20)
    ).all()
    metrics = db.execute(
        select(
            func.count(
                case(
                    (
                        (Message.role == "agent") & (Message.status == "sent"),
                        Message.id,
                    )
                )
            ).label("approved_drafts"),
            func.count(case((Message.feedback == "helpful", Message.id))).label("helpful_drafts"),
            func.count(case((Message.feedback == "not_helpful", Message.id))).label(
                "unhelpful_drafts"
            ),
        ).where(Message.workspace_id == workspace_id, Message.created_at >= period_start)
    ).one()
    email_conversations = int(
        db.scalar(
            select(func.count())
            .select_from(Conversation)
            .where(
                Conversation.workspace_id == workspace_id,
                Conversation.channel == "email",
                Conversation.created_at >= period_start,
            )
        )
        or 0
    )
    return {
        "period_start": period_start.isoformat(),
        "drafts_used": counter.drafts_used if counter else 0,
        "drafts_reserved": counter.drafts_reserved if counter else 0,
        "draft_limit": PLAN_DRAFT_LIMITS.get(plan, PLAN_DRAFT_LIMITS["free"]),
        "value_metrics": {
            "approved_ai_replies": int(metrics.approved_drafts or 0),
            "helpful_drafts": int(metrics.helpful_drafts or 0),
            "unhelpful_drafts": int(metrics.unhelpful_drafts or 0),
            "email_conversations": email_conversations,
        },
        "recent_runs": [
            {
                "id": run.id,
                "model": run.model,
                "prompt_tokens": run.prompt_tokens,
                "completion_tokens": run.completion_tokens,
                "cost_usd": run.cost_usd,
                "latency_ms": run.latency_ms,
                "status": run.status,
                "created_at": run.created_at.isoformat(),
            }
            for run in runs
        ],
    }


def _recover_stale_reservations(db: Session, workspace_id: str) -> None:
    cutoff = datetime.now(UTC) - timedelta(minutes=10)
    stale = db.scalars(
        select(UsageReservation).where(
            UsageReservation.workspace_id == workspace_id,
            UsageReservation.state == "reserved",
            UsageReservation.created_at < cutoff,
        )
    ).all()
    for reservation in stale:
        counter = db.scalar(
            select(UsageCounter).where(
                UsageCounter.workspace_id == workspace_id,
                UsageCounter.period_start == reservation.period_start,
            )
        )
        if counter is not None:
            counter.drafts_reserved = max(0, counter.drafts_reserved - 1)
        reservation.state = "released"
        reservation.finalized_at = datetime.now(UTC)
        run = db.scalar(
            select(AiRun).where(
                AiRun.workspace_id == workspace_id,
                AiRun.idempotency_key == reservation.idempotency_key,
            )
        )
        if run is not None and run.status == "running":
            run.status = "failed"
            run.error_code = "recovered_interrupted_run"
    if stale:
        db.flush()


def _serialize_workspace_write(db: Session, workspace_id: str) -> None:
    if db.bind is not None and db.bind.dialect.name == "sqlite":
        db.commit()
        db.execute(text("BEGIN IMMEDIATE"))
        exists = db.scalar(select(Workspace.id).where(Workspace.id == workspace_id))
    else:
        exists = db.scalar(
            select(Workspace.id).where(Workspace.id == workspace_id).with_for_update()
        )
    if not exists:
        db.rollback()
        raise HTTPException(
            status_code=404,
            detail={"code": "workspace_not_found", "message": "Workspace not found."},
        )


def _as_utc(value: datetime) -> datetime:
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def _optional_int(value: object) -> int | None:
    return value if isinstance(value, int) and value >= 0 else None
