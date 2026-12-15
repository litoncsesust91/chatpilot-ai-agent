from fastapi.testclient import TestClient


def test_simulated_conversation_and_closed_state(client: TestClient) -> None:
    signup = client.post(
        "/api/auth/signup",
        json={
            "email": "inbox@example.com",
            "password": "correct horse battery staple",
            "name": "Inbox Owner",
        },
    )
    assert signup.status_code == 201
    csrf = {"X-CSRF-Token": client.cookies["chatpilot_csrf"]}
    created = client.post(
        "/api/conversations",
        headers=csrf,
        json={"customer_name": "Pat", "subject": "Shipping", "first_message": "Where is my order?"},
    )
    assert created.status_code == 201
    conversation_id = created.json()["id"]
    assert created.json()["messages"][0]["role"] == "customer"

    reply = client.post(
        f"/api/conversations/{conversation_id}/messages",
        headers=csrf,
        json={"content": "I can check that for you."},
    )
    assert reply.status_code == 201
    assert reply.json()["role"] == "human"

    closed = client.patch(
        f"/api/conversations/{conversation_id}", headers=csrf, json={"status": "closed"}
    )
    assert closed.status_code == 200
    rejected = client.post(
        f"/api/conversations/{conversation_id}/messages",
        headers=csrf,
        json={"content": "A second reply"},
    )
    assert rejected.status_code == 409
    assert (
        client.patch(
            f"/api/conversations/{conversation_id}", headers=csrf, json={"status": "open"}
        ).status_code
        == 409
    )


def test_conversations_are_tenant_scoped(client: TestClient) -> None:
    client.post(
        "/api/auth/signup",
        json={
            "email": "one@example.com",
            "password": "correct horse battery staple",
            "name": "One",
        },
    )
    csrf_one = {"X-CSRF-Token": client.cookies["chatpilot_csrf"]}
    created = client.post(
        "/api/conversations",
        headers=csrf_one,
        json={"customer_name": "Customer", "subject": "Question", "first_message": "Hello"},
    )
    conversation_id = created.json()["id"]

    from fastapi.testclient import TestClient as NewClient

    from app.main import app

    other = NewClient(app)
    other.post(
        "/api/auth/signup",
        json={
            "email": "two@example.com",
            "password": "correct horse battery staple",
            "name": "Two",
        },
    )
    assert other.get(f"/api/conversations/{conversation_id}").status_code == 404
