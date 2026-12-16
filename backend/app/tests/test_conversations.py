from fastapi.testclient import TestClient
from sqlalchemy import event, update

from app.models.conversation import Conversation
from app.tests.conftest import TestSession, test_engine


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
    searched = client.get("/api/conversations", params={"search": "order"})
    assert searched.status_code == 200
    assert [item["id"] for item in searched.json()["items"]] == [conversation_id]
    assert searched.json()["items"][0]["latest_message"] == "Where is my order?"

    blank_reply = client.post(
        f"/api/conversations/{conversation_id}/messages",
        headers=csrf,
        json={"content": "   \n  "},
    )
    assert blank_reply.status_code == 422

    reply_headers = {**csrf, "Idempotency-Key": "simulated-reply-key-0001"}
    reply = client.post(
        f"/api/conversations/{conversation_id}/messages",
        headers=reply_headers,
        json={"content": "I can check that for you."},
    )
    assert reply.status_code == 201
    assert reply.json()["role"] == "human"
    replay = client.post(
        f"/api/conversations/{conversation_id}/messages",
        headers=reply_headers,
        json={"content": "I can check that for you."},
    )
    assert replay.status_code == 201
    assert replay.json()["id"] == reply.json()["id"]
    reused_key = client.post(
        f"/api/conversations/{conversation_id}/messages",
        headers=reply_headers,
        json={"content": "A different reply"},
    )
    assert reused_key.status_code == 409
    assert reused_key.json()["error"]["code"] == "idempotency_key_reused"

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


def test_conversation_list_query_count_does_not_grow_per_conversation(
    client: TestClient,
) -> None:
    client.post(
        "/api/auth/signup",
        json={
            "email": "query-count@example.com",
            "password": "correct horse battery staple",
            "name": "Query Count Owner",
        },
    )
    csrf = {"X-CSRF-Token": client.cookies["chatpilot_csrf"]}

    def create_conversation(index: int) -> None:
        response = client.post(
            "/api/conversations",
            headers=csrf,
            json={
                "customer_name": f"Customer {index}",
                "subject": f"Question {index}",
                "first_message": f"Message {index}",
            },
        )
        assert response.status_code == 201

    create_conversation(1)

    def count_selects() -> int:
        statements: list[str] = []

        def record_select(
            _connection: object,
            _cursor: object,
            statement: str,
            *_args: object,
        ) -> None:
            if statement.lstrip().upper().startswith("SELECT"):
                statements.append(statement)

        event.listen(test_engine, "before_cursor_execute", record_select)
        try:
            response = client.get("/api/conversations")
            assert response.status_code == 200
        finally:
            event.remove(test_engine, "before_cursor_execute", record_select)
        return len(statements)

    one_conversation_queries = count_selects()
    for index in range(2, 5):
        create_conversation(index)
    four_conversation_queries = count_selects()

    assert four_conversation_queries == one_conversation_queries


def test_conversation_list_pages_results_and_keeps_unread_total(client: TestClient) -> None:
    client.post(
        "/api/auth/signup",
        json={
            "email": "inbox-pages@example.com",
            "password": "correct horse battery staple",
            "name": "Inbox Pages Owner",
        },
    )
    csrf = {"X-CSRF-Token": client.cookies["chatpilot_csrf"]}
    conversation_ids = []
    for index in range(2):
        response = client.post(
            "/api/conversations",
            headers=csrf,
            json={
                "customer_name": f"Customer {index}",
                "subject": f"Question {index}",
                "first_message": f"Message {index}",
            },
        )
        assert response.status_code == 201
        conversation_ids.append(response.json()["id"])

    with TestSession() as db:
        db.execute(
            update(Conversation)
            .where(Conversation.id == conversation_ids[0])
            .values(unread_count=2)
        )
        db.execute(
            update(Conversation)
            .where(Conversation.id == conversation_ids[1])
            .values(unread_count=3)
        )
        db.commit()

    first_page = client.get("/api/conversations", params={"page": 1, "page_size": 1}).json()
    second_page = client.get("/api/conversations", params={"page": 2, "page_size": 1}).json()

    assert first_page["total"] == 2
    assert first_page["unread_total"] == 5
    assert first_page["page"] == 1
    assert len(first_page["items"]) == 1
    assert second_page["page"] == 2
    assert len(second_page["items"]) == 1
    assert first_page["items"][0]["id"] != second_page["items"][0]["id"]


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
    foreign_message_search = other.get("/api/conversations", params={"search": "Hello"})
    assert foreign_message_search.status_code == 200
    assert foreign_message_search.json()["total"] == 0
    assert foreign_message_search.json()["unread_total"] == 0
    assert foreign_message_search.json()["items"] == []
