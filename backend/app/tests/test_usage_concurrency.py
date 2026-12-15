from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path
from threading import Barrier

from fastapi import HTTPException
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from app import models as _models  # noqa: F401
from app.db import Base
from app.models.conversation import Conversation
from app.models.usage import UsageCounter
from app.models.workspace import Workspace
from app.services.usage import reserve_draft


def test_only_one_request_can_reserve_the_final_free_draft_slot(tmp_path: Path) -> None:
    engine = create_engine(
        f"sqlite:///{tmp_path / 'quota-race.db'}",
        connect_args={"check_same_thread": False, "timeout": 10},
    )
    Base.metadata.create_all(engine)
    session_factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    now = datetime.now(UTC)
    period_start = datetime(now.year, now.month, 1, tzinfo=UTC)
    with session_factory() as db:
        workspace = Workspace(id="workspace-race", name="Race test", slug="race-test")
        conversation = Conversation(
            id="conversation-race",
            workspace_id=workspace.id,
            customer_name="Customer",
            subject="Support question",
            status="open",
        )
        counter = UsageCounter(
            workspace_id=workspace.id,
            period_start=period_start,
            drafts_used=49,
            drafts_reserved=0,
        )
        db.add_all([workspace, conversation, counter])
        db.commit()

    barrier = Barrier(2)

    def attempt(key: str) -> str:
        with session_factory() as db:
            barrier.wait(timeout=5)
            try:
                reserve_draft(db, "workspace-race", "conversation-race", "free", "test", key)
                return "reserved"
            except HTTPException as error:
                if error.status_code != 402:
                    raise
                return "over_quota"

    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(executor.map(attempt, ["race-request-0001", "race-request-0002"]))

    with session_factory() as db:
        final_counter = db.scalar(select(UsageCounter))
        assert final_counter is not None
        assert final_counter.drafts_used == 49
        assert final_counter.drafts_reserved == 1

    assert sorted(results) == ["over_quota", "reserved"]
    engine.dispose()
