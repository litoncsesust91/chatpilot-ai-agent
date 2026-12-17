from fastapi.testclient import TestClient
from sqlalchemy import select

from app.models.membership import Membership
from app.models.subscription import Subscription
from app.tests.conftest import TestSession


def test_tone_presets_are_pro_only_and_downgrade_to_professional(client: TestClient) -> None:
    signup = client.post(
        "/api/auth/signup",
        json={
            "email": "tone-owner@example.com",
            "password": "correct horse battery staple",
            "name": "Owner",
        },
    )
    assert signup.status_code == 201
    csrf = {"X-CSRF-Token": client.cookies["chatpilot_csrf"]}
    workspace = client.get("/api/workspace")
    assert workspace.status_code == 200
    assert workspace.json()["tone_preset"] == "professional"

    denied = client.patch(
        "/api/workspace", headers=csrf, json={"tone_preset": "friendly"}
    )
    assert denied.status_code == 402
    assert denied.json()["error"]["code"] == "tone_presets_pro_only"

    workspace_id = workspace.json()["id"]
    with TestSession() as db:
        subscription = db.scalar(
            select(Subscription).where(Subscription.workspace_id == workspace_id)
        )
        assert subscription is not None
        subscription.plan = "pro"
        db.commit()

    saved = client.patch("/api/workspace", headers=csrf, json={"tone_preset": "friendly"})
    assert saved.status_code == 200
    assert saved.json()["tone_preset"] == "friendly"

    with TestSession() as db:
        subscription = db.scalar(
            select(Subscription).where(Subscription.workspace_id == workspace_id)
        )
        assert subscription is not None
        subscription.plan = "free"
        db.commit()

    assert client.get("/api/workspace").json()["tone_preset"] == "professional"


def test_order_verification_defaults_to_phone_and_owner_can_switch_to_email(
    client: TestClient,
) -> None:
    signup = client.post(
        "/api/auth/signup",
        json={
            "email": "verification-owner@example.com",
            "password": "correct horse battery staple",
            "name": "Owner",
        },
    )
    assert signup.status_code == 201
    workspace = client.get("/api/workspace")
    assert workspace.status_code == 200
    assert workspace.json()["order_verification_method"] == "phone"

    saved = client.patch(
        "/api/workspace",
        headers={"X-CSRF-Token": client.cookies["chatpilot_csrf"]},
        json={"order_verification_method": "email"},
    )
    assert saved.status_code == 200
    assert saved.json()["order_verification_method"] == "email"


def test_non_owner_cannot_change_order_verification_method(client: TestClient) -> None:
    signup = client.post(
        "/api/auth/signup",
        json={
            "email": "verification-member@example.com",
            "password": "correct horse battery staple",
            "name": "Member",
        },
    )
    assert signup.status_code == 201
    workspace_id = client.get("/api/workspace").json()["id"]
    with TestSession() as db:
        membership = db.scalar(
            select(Membership).where(Membership.workspace_id == workspace_id)
        )
        assert membership is not None
        membership.role = "member"
        db.commit()

    response = client.patch(
        "/api/workspace",
        headers={"X-CSRF-Token": client.cookies["chatpilot_csrf"]},
        json={"order_verification_method": "email"},
    )
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "owner_required"
