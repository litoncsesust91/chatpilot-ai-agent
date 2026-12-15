from fastapi.testclient import TestClient

from app.models.subscription import Subscription
from app.tests.conftest import TestSession


def signed_up(client: TestClient, email: str) -> None:
    response = client.post(
        "/api/auth/signup",
        json={"email": email, "password": "correct horse battery staple", "name": "Shop Owner"},
    )
    assert response.status_code == 201


def csrf(client: TestClient) -> dict[str, str]:
    return {"X-CSRF-Token": client.cookies["chatpilot_csrf"]}


def test_faq_crud_is_scoped_to_the_authenticated_workspace(client: TestClient) -> None:
    signed_up(client, "alpha@example.com")
    created = client.post(
        "/api/faqs",
        headers=csrf(client),
        json={
            "question": "When do you ship?",
            "answer": "Within two business days.",
            "tags": [" Shipping ", "shipping"],
        },
    )
    assert created.status_code == 201
    faq_id = created.json()["id"]
    assert created.json()["tags"] == ["shipping"]
    listed = client.get("/api/faqs")
    assert listed.json()["total"] == 1

    from app.main import app

    other = TestClient(app)
    signed_up(other, "beta@example.com")
    assert other.get(f"/api/faqs/{faq_id}").status_code == 404
    assert (
        other.patch(
            f"/api/faqs/{faq_id}", headers=csrf(other), json={"answer": "private"}
        ).status_code
        == 404
    )
    assert other.delete(f"/api/faqs/{faq_id}", headers=csrf(other)).status_code == 404

    updated = client.patch(
        f"/api/faqs/{faq_id}", headers=csrf(client), json={"answer": "Updated answer"}
    )
    assert updated.status_code == 200
    assert updated.json()["answer"] == "Updated answer"
    assert client.delete(f"/api/faqs/{faq_id}", headers=csrf(client)).status_code == 204


def test_free_plan_enforces_twenty_five_faq_limit(client: TestClient) -> None:
    signed_up(client, "limit@example.com")
    for index in range(25):
        response = client.post(
            "/api/faqs",
            headers=csrf(client),
            json={"question": f"Question {index}?", "answer": f"Answer {index}."},
        )
        assert response.status_code == 201
    response = client.post(
        "/api/faqs", headers=csrf(client), json={"question": "One more?", "answer": "No."}
    )
    assert response.status_code == 402
    assert response.json()["error"]["code"] == "faq_limit_reached"


def test_pro_plan_allows_more_than_twenty_five_faqs(client: TestClient) -> None:
    signed_up(client, "pro-faq@example.com")
    workspace_id = client.get("/api/auth/me").json()["workspace"]["id"]
    with TestSession() as db:
        subscription = db.query(Subscription).filter_by(workspace_id=workspace_id).one()
        subscription.plan = "pro"
        db.commit()

    headers = csrf(client)
    for index in range(26):
        response = client.post(
            "/api/faqs",
            headers=headers,
            json={"question": f"Question {index}?", "answer": f"Answer {index}."},
        )
        assert response.status_code == 201
