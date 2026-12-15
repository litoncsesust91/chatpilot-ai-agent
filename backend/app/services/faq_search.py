import re

from sqlalchemy.orm import Session

from app.models.faq import FAQ
from app.services.tenancy import workspace_faq_query

TOKEN_RE = re.compile(r"[a-z0-9]{2,}", re.IGNORECASE)


def search_faqs(db: Session, workspace_id: str, query: str, limit: int = 5) -> list[FAQ]:
    query_terms = set(TOKEN_RE.findall(query.casefold()))
    if not query_terms:
        return []
    faqs = db.scalars(
        workspace_faq_query(workspace_id).order_by(FAQ.created_at.desc()).limit(200)
    ).all()
    scored: list[tuple[float, FAQ]] = []
    for faq in faqs:
        question = faq.question.casefold()
        answer = faq.answer.casefold()
        question_terms = set(TOKEN_RE.findall(question))
        answer_terms = set(TOKEN_RE.findall(answer))
        overlap = len(query_terms & question_terms) * 3 + len(query_terms & answer_terms)
        phrase_bonus = 5 if query.casefold().strip() in question else 0
        score = overlap + phrase_bonus
        if score:
            scored.append((score, faq))
    scored.sort(key=lambda item: (-item[0], item[1].created_at, item[1].id))
    return [faq for _, faq in scored[:limit]]
