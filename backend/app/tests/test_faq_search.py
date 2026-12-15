from datetime import UTC, datetime

from fastapi.testclient import TestClient

from app.models.faq import FAQ
from app.services.faq_search import search_faqs
from app.tests.conftest import TestSession


def test_faq_search_ranks_question_matches_above_answer_only_matches(
    client: TestClient,
) -> None:
    client.post(
        "/api/auth/signup",
        json={
            "email": "search-owner@example.com",
            "password": "correct horse battery staple",
            "name": "Owner",
        },
    )
    workspace_id = client.get("/api/auth/me").json()["workspace"]["id"]
    created_at = datetime(2025, 1, 1, tzinfo=UTC)
    with TestSession() as db:
        db.add_all(
            [
                FAQ(
                    id="faq-exact",
                    workspace_id=workspace_id,
                    question="Shipping return policy overview",
                    answer="Ask our team if you need help.",
                    tags=[],
                    created_at=created_at,
                ),
                FAQ(
                    id="faq-question-match",
                    workspace_id=workspace_id,
                    question="Shipping options",
                    answer="Contact support about returns.",
                    tags=[],
                    created_at=created_at,
                ),
                FAQ(
                    id="faq-answer-match",
                    workspace_id=workspace_id,
                    question="Order help",
                    answer="Read about shipping and return policies.",
                    tags=[],
                    created_at=created_at,
                ),
            ]
        )
        db.commit()
        results = search_faqs(db, workspace_id, "shipping return")

    assert [faq.id for faq in results] == [
        "faq-exact",
        "faq-question-match",
        "faq-answer-match",
    ]
