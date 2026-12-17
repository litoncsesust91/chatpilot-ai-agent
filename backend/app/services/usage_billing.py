from collections.abc import Sequence
from datetime import UTC, datetime
from decimal import ROUND_HALF_UP, Decimal
from typing import Any, cast
from uuid import uuid4

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models.ai_run import AiRun
from app.models.membership import Membership
from app.models.subscription import Subscription
from app.models.usage_billing import (
    BillingCalculation,
    MessageUsageEvent,
    UsageRate,
    UsageRateCard,
)
from app.models.user import User
from app.models.workspace import Workspace

MESSAGE_OUTCOMES = {"accepted", "delivered", "failed", "undelivered", "unknown"}
METERS = ("ai_draft", "sms", "email")


def record_message_usage(
    db: Session,
    *,
    workspace_id: str,
    event_key: str,
    channel: str,
    purpose: str,
    provider: str,
    outcome: str,
    provider_message_id: str | None = None,
    provider_cost_micros: int | None = None,
    occurred_at: datetime | None = None,
) -> MessageUsageEvent:
    if channel not in {"sms", "email"} or outcome not in MESSAGE_OUTCOMES:
        raise ValueError("Invalid message usage channel or outcome.")
    event = db.scalar(
        select(MessageUsageEvent)
        .where(
            MessageUsageEvent.workspace_id == workspace_id,
            MessageUsageEvent.event_key == event_key,
        )
        .with_for_update()
    )
    if event is None:
        event = MessageUsageEvent(
            workspace_id=workspace_id,
            event_key=event_key,
            channel=channel,
            purpose=purpose,
            provider=provider,
            outcome=outcome,
            provider_message_id=provider_message_id,
            provider_cost_micros=provider_cost_micros,
            occurred_at=occurred_at or datetime.now(UTC),
        )
        db.add(event)
        db.flush()
        return event
    if (event.channel, event.purpose, event.provider) != (channel, purpose, provider):
        raise ValueError("A message usage event key cannot be reused for different usage.")
    event.outcome = _next_outcome(event.outcome, outcome)
    if provider_message_id:
        event.provider_message_id = provider_message_id
    if provider_cost_micros is not None:
        event.provider_cost_micros = provider_cost_micros
    return event


def _next_outcome(current: str, incoming: str) -> str:
    precedence = {"unknown": 0, "accepted": 1, "delivered": 2, "failed": 2, "undelivered": 2}
    if precedence[incoming] >= precedence[current]:
        return incoming
    return current


def parse_period(value: str | None, now: datetime | None = None) -> tuple[datetime, datetime, str]:
    if value is None:
        current = now or datetime.now(UTC)
        year, month = current.year, current.month
    else:
        try:
            year_text, month_text = value.split("-", maxsplit=1)
            year, month = int(year_text), int(month_text)
            if len(year_text) != 4 or not 1 <= month <= 12:
                raise ValueError
        except ValueError as error:
            raise ValueError("Period must be a calendar month formatted YYYY-MM.") from error
    start = datetime(year, month, 1, tzinfo=UTC)
    if month == 12:
        end = datetime(year + 1, 1, 1, tzinfo=UTC)
    else:
        end = datetime(year, month + 1, 1, tzinfo=UTC)
    return start, end, f"{year:04d}-{month:02d}"


def create_rate_card(
    db: Session,
    *,
    creator_user_id: str,
    effective_month: str,
    currency: str,
    rates: list[dict[str, Any]],
) -> UsageRateCard:
    effective_at, _end, normalized_month = parse_period(effective_month)
    if normalized_month != effective_month:
        raise ValueError("Effective month must use YYYY-MM format.")
    existing = db.scalar(
        select(UsageRateCard).where(UsageRateCard.effective_at == effective_at)
    )
    if existing is not None:
        raise ValueError("A rate card already exists for that effective month.")
    version = int(db.scalar(select(func.max(UsageRateCard.version))) or 0) + 1
    card = UsageRateCard(
        id=str(uuid4()),
        version=version,
        currency=currency,
        effective_at=effective_at,
        created_by_user_id=creator_user_id,
    )
    db.add(card)
    db.flush()
    for item in rates:
        db.add(
            UsageRate(
                id=str(uuid4()),
                rate_card_id=card.id,
                plan=str(item["plan"]),
                meter=str(item["meter"]),
                unit_price_micros=int(item["unit_price_micros"]),
                included_units=int(item["included_units"]),
                billable_outcomes=[str(outcome) for outcome in item["billable_outcomes"]],
            )
        )
    try:
        db.commit()
    except IntegrityError as error:
        db.rollback()
        raise ValueError("Rate card version conflict. Refresh and try again.") from error
    db.refresh(card)
    return card


def rate_card_payload(db: Session, card: UsageRateCard) -> dict[str, object]:
    rates = db.scalars(select(UsageRate).where(UsageRate.rate_card_id == card.id)).all()
    return {
        "id": card.id,
        "version": card.version,
        "currency": card.currency,
        "effective_month": card.effective_at.strftime("%Y-%m"),
        "created_at": card.created_at.isoformat(),
        "rates": [
            {
                "plan": rate.plan,
                "meter": rate.meter,
                "unit_price_micros": rate.unit_price_micros,
                "included_units": rate.included_units,
                "billable_outcomes": rate.billable_outcomes,
            }
            for rate in rates
        ],
    }


def active_rate_card(db: Session, period_start: datetime) -> UsageRateCard | None:
    return db.scalar(
        select(UsageRateCard)
        .where(UsageRateCard.effective_at <= period_start)
        .order_by(UsageRateCard.effective_at.desc(), UsageRateCard.version.desc())
        .limit(1)
    )


def workspace_plan_for_period(db: Session, workspace_id: str, period_start: datetime) -> str:
    subscription = db.scalar(
        select(Subscription).where(Subscription.workspace_id == workspace_id)
    )
    return _plan_for_subscription(subscription, period_start)


def _plan_for_subscription(subscription: Subscription | None, period_start: datetime) -> str:
    if (
        subscription
        and subscription.plan == "pro"
        and subscription.status in {"active", "trialing"}
    ):
        return "pro"
    if (
        subscription
        and subscription.plan == "pro"
        and subscription.status == "canceled"
        and subscription.current_period_end
        and _utc(subscription.current_period_end) > period_start
    ):
        return "pro"
    return "free"


def billing_preview(
    db: Session, workspace_id: str, plan: str, period: str | None = None
) -> dict[str, object]:
    start, end, normalized_period = parse_period(period)
    run_count, ai_cost = db.execute(
        select(
            func.count(AiRun.id),
            func.coalesce(func.sum(AiRun.cost_usd), 0.0),
        ).where(
            AiRun.workspace_id == workspace_id,
            AiRun.status == "completed",
            AiRun.created_at >= start,
            AiRun.created_at < end,
        )
    ).one()
    grouped = db.execute(
        select(
            MessageUsageEvent.channel,
            MessageUsageEvent.purpose,
            MessageUsageEvent.provider,
            MessageUsageEvent.outcome,
            func.sum(MessageUsageEvent.quantity),
            func.coalesce(func.sum(MessageUsageEvent.provider_cost_micros), 0),
        )
        .where(
            MessageUsageEvent.workspace_id == workspace_id,
            MessageUsageEvent.occurred_at >= start,
            MessageUsageEvent.occurred_at < end,
        )
        .group_by(
            MessageUsageEvent.channel,
            MessageUsageEvent.purpose,
            MessageUsageEvent.provider,
            MessageUsageEvent.outcome,
        )
    ).all()
    message_groups: list[dict[str, Any]] = [
        {
            "channel": channel,
            "purpose": purpose,
            "provider": provider,
            "outcome": outcome,
            "quantity": int(quantity or 0),
            "provider_cost_micros": int(provider_cost or 0),
        }
        for channel, purpose, provider, outcome, quantity, provider_cost in grouped
    ]
    provider_cost_micros = sum(int(group["provider_cost_micros"]) for group in message_groups)
    provider_cost_micros += _money_micros(ai_cost)
    card = active_rate_card(db, start)
    if card is None:
        return {
            "configured": False,
            "period": normalized_period,
            "period_start": start.isoformat(),
            "period_end": end.isoformat(),
            "currency": None,
            "rate_card": None,
            "calculation_id": None,
            "total_micros": None,
            "provider_cost_micros": provider_cost_micros,
            "meters": [],
            "message_groups": message_groups,
            "ai_drafts": int(run_count or 0),
            "message_count": sum(int(group["quantity"]) for group in message_groups),
        }
    calculation = _refresh_calculation(
        db,
        workspace_id=workspace_id,
        plan=plan,
        start=start,
        end=end,
        card=card,
        ai_drafts=int(run_count or 0),
        message_groups=message_groups,
        provider_cost_micros=provider_cost_micros,
    )
    return {
        "configured": True,
        "period": normalized_period,
        "period_start": start.isoformat(),
        "period_end": end.isoformat(),
        "currency": calculation.currency,
        "rate_card": {"id": card.id, "version": card.version},
        "calculation_id": calculation.id,
        "calculated_at": calculation.updated_at.isoformat(),
        "total_micros": calculation.total_micros,
        "provider_cost_micros": provider_cost_micros,
        "meters": calculation.breakdown["meters"],
        "message_groups": calculation.breakdown["message_groups"],
        "ai_drafts": int(run_count or 0),
        "message_count": sum(int(group["quantity"]) for group in message_groups),
    }


def _refresh_calculation(
    db: Session,
    *,
    workspace_id: str,
    plan: str,
    start: datetime,
    end: datetime,
    card: UsageRateCard,
    ai_drafts: int,
    message_groups: list[dict[str, Any]],
    provider_cost_micros: int,
) -> BillingCalculation:
    rates = db.scalars(select(UsageRate).where(UsageRate.rate_card_id == card.id)).all()
    meter_lines, total_micros = _meter_calculation(plan, ai_drafts, message_groups, rates)
    breakdown: dict[str, object] = {
        "plan": plan,
        "meters": meter_lines,
        "message_groups": message_groups,
        "provider_cost_micros": provider_cost_micros,
    }
    calculation = db.scalar(
        select(BillingCalculation)
        .where(
            BillingCalculation.workspace_id == workspace_id,
            BillingCalculation.period_start == start,
            BillingCalculation.period_end == end,
            BillingCalculation.rate_card_id == card.id,
        )
        .with_for_update()
    )
    now = datetime.now(UTC)
    if calculation is None:
        calculation = BillingCalculation(
            workspace_id=workspace_id,
            period_start=start,
            period_end=end,
            rate_card_id=card.id,
            currency=card.currency,
            total_micros=total_micros,
            breakdown=breakdown,
            created_at=now,
            updated_at=now,
        )
        db.add(calculation)
        try:
            db.commit()
        except IntegrityError:
            db.rollback()
            calculation = db.scalar(
                select(BillingCalculation).where(
                    BillingCalculation.workspace_id == workspace_id,
                    BillingCalculation.period_start == start,
                    BillingCalculation.period_end == end,
                    BillingCalculation.rate_card_id == card.id,
                )
            )
            if calculation is None:
                raise
            return calculation
    else:
        calculation.total_micros = total_micros
        calculation.breakdown = breakdown
        calculation.updated_at = now
        db.commit()
    db.refresh(calculation)
    return calculation


def _meter_calculation(
    plan: str,
    ai_drafts: int,
    message_groups: list[dict[str, Any]],
    rates: Sequence[UsageRate],
) -> tuple[list[dict[str, object]], int]:
    rate_by_meter = {rate.meter: rate for rate in rates if rate.plan == plan}
    message_qty: dict[str, int] = {}
    for meter in ("sms", "email"):
        rate = rate_by_meter.get(meter)
        billable_outcomes = rate.billable_outcomes if rate else []
        message_qty[meter] = sum(
            int(group["quantity"])
            for group in message_groups
            if group["channel"] == meter and group["outcome"] in billable_outcomes
        )
    quantities = {"ai_draft": ai_drafts, **message_qty}
    meter_lines: list[dict[str, object]] = []
    total_micros = 0
    for meter in METERS:
        rate = rate_by_meter.get(meter)
        if rate is None:
            raise RuntimeError("The active rate card is incomplete for this plan.")
        used = quantities[meter]
        billable = max(0, used - rate.included_units)
        charge_micros = billable * rate.unit_price_micros
        total_micros += charge_micros
        meter_lines.append(
            {
                "meter": meter,
                "used_units": used,
                "included_units": rate.included_units,
                "billable_units": billable,
                "unit_price_micros": rate.unit_price_micros,
                "billable_outcomes": rate.billable_outcomes,
                "charge_micros": charge_micros,
            }
        )
    return meter_lines, total_micros


def platform_workspace_rows(
    db: Session,
    *,
    period: str | None,
    search: str | None,
    channel: str | None,
    purpose: str | None,
    provider: str | None,
    outcome: str | None,
    limit: int = 50,
    offset: int = 0,
) -> dict[str, object]:
    start, end, normalized_period = parse_period(period)
    owner_email = (
        select(User.email)
        .join(Membership, Membership.user_id == User.id)
        .where(Membership.workspace_id == Workspace.id, Membership.role == "owner")
        .order_by(User.email)
        .limit(1)
        .scalar_subquery()
    )
    owner_name = (
        select(User.name)
        .join(Membership, Membership.user_id == User.id)
        .where(Membership.workspace_id == Workspace.id, Membership.role == "owner")
        .order_by(User.email)
        .limit(1)
        .scalar_subquery()
    )
    query = select(Workspace, owner_name, owner_email).order_by(Workspace.name, Workspace.id)
    count_query = select(func.count(Workspace.id))
    if search:
        term = f"%{search.strip()[:120]}%"
        owner_match = (
            select(Membership.id)
            .join(User, User.id == Membership.user_id)
            .where(
                Membership.workspace_id == Workspace.id,
                Membership.role == "owner",
                (User.name.ilike(term) | User.email.ilike(term)),
            )
            .exists()
        )
        search_filter = Workspace.name.ilike(term) | owner_match
        query = query.where(search_filter)
        count_query = count_query.where(search_filter)
    total_workspaces = int(db.scalar(count_query) or 0)
    workspaces = db.execute(query).all()
    workspace_records = cast(list[tuple[Workspace, str | None, str | None]], workspaces)
    workspace_ids = [workspace.id for workspace, _name, _email in workspace_records]
    subscriptions = db.scalars(
        select(Subscription).where(Subscription.workspace_id.in_(workspace_ids))
    ).all() if workspace_ids else []
    subscription_by_workspace = {item.workspace_id: item for item in subscriptions}
    ai_usage_rows = db.execute(
        select(
            AiRun.workspace_id,
            func.count(AiRun.id),
            func.coalesce(func.sum(AiRun.cost_usd), 0.0),
        )
        .where(
            AiRun.workspace_id.in_(workspace_ids),
            AiRun.status == "completed",
            AiRun.created_at >= start,
            AiRun.created_at < end,
        )
        .group_by(AiRun.workspace_id)
    ).all() if workspace_ids else []
    ai_usage_by_workspace = {
        workspace_id: (int(count or 0), cost)
        for workspace_id, count, cost in ai_usage_rows
    }
    usage_rows = db.execute(
        select(
            MessageUsageEvent.workspace_id,
            MessageUsageEvent.channel,
            MessageUsageEvent.purpose,
            MessageUsageEvent.provider,
            MessageUsageEvent.outcome,
            func.sum(MessageUsageEvent.quantity),
            func.coalesce(func.sum(MessageUsageEvent.provider_cost_micros), 0),
        )
        .where(
            MessageUsageEvent.workspace_id.in_(workspace_ids),
            MessageUsageEvent.occurred_at >= start,
            MessageUsageEvent.occurred_at < end,
        )
        .group_by(
            MessageUsageEvent.workspace_id,
            MessageUsageEvent.channel,
            MessageUsageEvent.purpose,
            MessageUsageEvent.provider,
            MessageUsageEvent.outcome,
        )
    ).all() if workspace_ids else []
    message_groups_by_workspace: dict[str, list[dict[str, Any]]] = {}
    for (
        workspace_id,
        event_channel,
        event_purpose,
        event_provider,
        event_outcome,
        quantity,
        cost,
    ) in usage_rows:
        message_groups_by_workspace.setdefault(workspace_id, []).append(
            {
                "channel": event_channel,
                "purpose": event_purpose,
                "provider": event_provider,
                "outcome": event_outcome,
                "quantity": int(quantity or 0),
                "provider_cost_micros": int(cost or 0),
            }
        )

    rows: list[dict[str, object]] = []
    rate_card = active_rate_card(db, start)
    rates = (
        db.scalars(select(UsageRate).where(UsageRate.rate_card_id == rate_card.id)).all()
        if rate_card
        else []
    )
    configured = rate_card is not None
    total_micros = 0
    provider_cost_micros = 0
    ai_drafts = 0
    message_count = 0
    filtered_group_totals: dict[tuple[str, str, str, str], dict[str, Any]] = {}
    for index, (workspace, name, email) in enumerate(workspace_records):
        plan = _plan_for_subscription(subscription_by_workspace.get(workspace.id), start)
        ai_count, ai_cost = ai_usage_by_workspace.get(workspace.id, (0, 0.0))
        message_groups = message_groups_by_workspace.get(workspace.id, [])
        if rate_card:
            _meter_lines, workspace_total = _meter_calculation(
                plan, ai_count, message_groups, rates
            )
            total_micros += workspace_total
        provider_cost_micros += _money_micros(ai_cost)
        provider_cost_micros += sum(int(group["provider_cost_micros"]) for group in message_groups)
        ai_drafts += ai_count
        message_count += sum(int(group["quantity"]) for group in message_groups)
        group_filters = {
            "channel": channel,
            "purpose": purpose,
            "provider": provider,
            "outcome": outcome,
        }
        groups = [
            group
            for group in message_groups
            if all(
                not value or str(group[key]).casefold() == value.strip().casefold()
                for key, value in group_filters.items()
            )
        ]
        for group in groups:
            group_key = (
                str(group["channel"]),
                str(group["purpose"]),
                str(group["provider"]),
                str(group["outcome"]),
            )
            total_group = filtered_group_totals.setdefault(
                group_key,
                {
                    "channel": group_key[0],
                    "purpose": group_key[1],
                    "provider": group_key[2],
                    "outcome": group_key[3],
                    "quantity": 0,
                    "provider_cost_micros": 0,
                },
            )
            total_group["quantity"] += int(group["quantity"])
            total_group["provider_cost_micros"] += int(group["provider_cost_micros"])
        if offset <= index < offset + limit:
            preview = billing_preview(db, workspace.id, plan, normalized_period)
            rows.append({
                "workspace_id": workspace.id,
                "workspace_name": workspace.name,
                "owner_name": name,
                "owner_email": email,
                "plan": plan,
                "billing": preview,
                "filtered_message_groups": groups,
            })
    next_offset = offset + limit if offset + limit < total_workspaces else None
    return {
        "period": normalized_period,
        "workspaces": rows,
        "summary": {
            "workspace_count": total_workspaces,
            "currency": rate_card.currency if rate_card else None,
            "total_micros": total_micros if configured else None,
            "provider_cost_micros": provider_cost_micros,
            "ai_drafts": ai_drafts,
            "message_count": message_count,
            "filtered_message_count": sum(
                int(group["quantity"]) for group in filtered_group_totals.values()
            ),
            "filtered_message_groups": list(filtered_group_totals.values()),
        },
        "limit": limit,
        "offset": offset,
        "total_workspaces": total_workspaces,
        "next_offset": next_offset,
    }


def _money_micros(value: object) -> int:
    try:
        amount = Decimal(str(value)) * Decimal(1_000_000)
    except Exception:
        return 0
    return int(amount.quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def _utc(value: datetime) -> datetime:
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)
