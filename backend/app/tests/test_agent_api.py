from fastapi.testclient import TestClient
from sqlalchemy import select

from app.models.subscription import Subscription
from app.models.usage import UsageCounter
from app.services.usage import current_period_start
from app.tests.conftest import TestSession


def test_draft_flow_is_idempotent_and_requires_human_approval(client: TestClient) -> None:
    client.post(
        "/api/auth/signup",
        json={
            "email": "agent@example.com",
            "password": "correct horse battery staple",
            "name": "Agent Owner",
        },
    )
    csrf = {"X-CSRF-Token": client.cookies["chatpilot_csrf"]}
    faq = client.post(
        "/api/faqs",
        headers=csrf,
        json={
            "question": "How long does standard shipping take?",
            "answer": "Standard shipping usually takes 3–5 business days.",
        },
    )
    assert faq.status_code == 201
    conversation = client.post(
        "/api/conversations",
        headers=csrf,
        json={
            "customer_name": "Pat",
            "subject": "Shipping",
            "first_message": "How long does shipping take?",
        },
    )
    conversation_id = conversation.json()["id"]
    key = "same-request-key-0001"

    result = client.post(
        f"/api/conversations/{conversation_id}/draft", headers={**csrf, "Idempotency-Key": key}
    )
    assert result.status_code == 200
    data = result.json()
    assert data["status"] == "completed"
    assert data["draft"]["status"] == "draft"
    assert data["draft"]["citations"][0]["faq_id"] == faq.json()["id"]
    draft_id = data["draft"]["id"]

    replay = client.post(
        f"/api/conversations/{conversation_id}/draft", headers={**csrf, "Idempotency-Key": key}
    )
    assert replay.status_code == 200
    assert replay.json()["draft"]["id"] == draft_id
    assert client.get("/api/usage").json()["drafts_used"] == 1

    edit = client.patch(
        f"/api/messages/{draft_id}", headers=csrf, json={"content": "Edited by a person."}
    )
    assert edit.status_code == 200
    assert edit.json()["content"] == "Edited by a person."
    sent = client.post(f"/api/messages/{draft_id}/send", headers=csrf)
    assert sent.status_code == 200
    assert sent.json()["status"] == "sent"
    assert client.post(f"/api/messages/{draft_id}/send", headers=csrf).status_code == 409
    feedback = client.post(
        f"/api/messages/{draft_id}/feedback", headers=csrf, json={"value": "helpful"}
    )
    assert feedback.status_code == 204
    metrics = client.get("/api/usage").json()["value_metrics"]
    assert metrics["approved_ai_replies"] == 1
    assert metrics["helpful_drafts"] == 1


def test_unsupported_questions_escalate_without_using_draft_quota(client: TestClient) -> None:
    client.post(
        "/api/auth/signup",
        json={
            "email": "escalate@example.com",
            "password": "correct horse battery staple",
            "name": "Owner",
        },
    )
    csrf = {"X-CSRF-Token": client.cookies["chatpilot_csrf"]}
    conversation = client.post(
        "/api/conversations",
        headers=csrf,
        json={
            "customer_name": "Customer",
            "subject": "Medical advice",
            "first_message": "Can you diagnose this rash?",
        },
    )
    result = client.post(
        f"/api/conversations/{conversation.json()['id']}/draft",
        headers={**csrf, "Idempotency-Key": "unsupported-question-001"},
    )
    assert result.status_code == 200
    assert result.json()["escalated"] is True
    assert result.json()["reason"]
    assert client.get("/api/usage").json()["drafts_used"] == 0


def test_quota_is_reserved_atomically_before_a_draft(client: TestClient) -> None:
    client.post(
        "/api/auth/signup",
        json={
            "email": "quota@example.com",
            "password": "correct horse battery staple",
            "name": "Owner",
        },
    )
    csrf = {"X-CSRF-Token": client.cookies["chatpilot_csrf"]}
    conversation = client.post(
        "/api/conversations",
        headers=csrf,
        json={
            "customer_name": "Customer",
            "subject": "Shipping",
            "first_message": "Where is my order?",
        },
    )
    workspace_id = client.get("/api/auth/me").json()["workspace"]["id"]
    with TestSession() as db:
        from app.models.usage import UsageCounter
        from app.services.usage import current_period_start

        period_start = current_period_start(db, workspace_id, "free")
        db.add(
            UsageCounter(
                workspace_id=workspace_id,
                period_start=period_start,
                drafts_used=50,
                drafts_reserved=0,
            )
        )
        db.commit()
    assert conversation.status_code == 201
    response = client.post(
        f"/api/conversations/{conversation.json()['id']}/draft",
        headers={**csrf, "Idempotency-Key": "quota-request-0001"},
    )
    assert response.status_code == 402
    assert response.json()["error"]["code"] == "draft_limit_reached"
    assert client.get("/api/usage").json()["drafts_used"] == 50


def test_pro_plan_allows_two_thousand_drafts_then_blocks_the_next(client: TestClient) -> None:
    client.post(
        "/api/auth/signup",
        json={
            "email": "pro-quota@example.com",
            "password": "correct horse battery staple",
            "name": "Owner",
        },
    )
    csrf = {"X-CSRF-Token": client.cookies["chatpilot_csrf"]}
    faq = client.post(
        "/api/faqs",
        headers=csrf,
        json={"question": "Shipping time?", "answer": "3 to 5 business days."},
    )
    conversation = client.post(
        "/api/conversations",
        headers=csrf,
        json={
            "customer_name": "Customer",
            "subject": "Shipping",
            "first_message": "How long does shipping take?",
        },
    )
    assert faq.status_code == conversation.status_code == 201
    workspace_id = client.get("/api/auth/me").json()["workspace"]["id"]
    with TestSession() as db:
        subscription = db.scalar(
            select(Subscription).where(Subscription.workspace_id == workspace_id)
        )
        assert subscription is not None
        subscription.plan = "pro"
        db.add(
            UsageCounter(
                workspace_id=workspace_id,
                period_start=current_period_start(db, workspace_id, "pro"),
                drafts_used=1999,
                drafts_reserved=0,
            )
        )
        db.commit()

    conversation_id = conversation.json()["id"]
    last_allowed = client.post(
        f"/api/conversations/{conversation_id}/draft",
        headers={**csrf, "Idempotency-Key": "pro-quota-last-slot-001"},
    )
    assert last_allowed.status_code == 200
    assert client.get("/api/usage").json()["drafts_used"] == 2000

    over_limit = client.post(
        f"/api/conversations/{conversation_id}/draft",
        headers={**csrf, "Idempotency-Key": "pro-quota-over-limit-001"},
    )
    assert over_limit.status_code == 402
    assert over_limit.json()["error"]["code"] == "draft_limit_reached"
