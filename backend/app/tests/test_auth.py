from typing import cast

from fastapi.testclient import TestClient


def signup(client: TestClient, email: str = "owner@example.com") -> dict[str, str]:
    response = client.post(
        "/api/auth/signup",
        json={
            "email": email,
            "password": "correct horse battery staple",
            "name": "Owner",
            "workspace_name": "Shop Workspace",
        },
    )
    assert response.status_code == 201
    return cast(dict[str, str], response.json())


def csrf_headers(client: TestClient) -> dict[str, str]:
    return {"X-CSRF-Token": client.cookies["chatpilot_csrf"]}


def test_signup_creates_workspace_and_secure_session(client: TestClient) -> None:
    signup(client)
    session_cookie = next(
        cookie for cookie in client.cookies.jar if cookie.name == "chatpilot_session"
    )
    assert session_cookie.has_nonstandard_attr("HttpOnly")
    response = client.get("/api/auth/me")
    assert response.status_code == 200
    assert response.json()["workspace"]["name"] == "Shop Workspace"
    assert response.json()["workspace"]["role"] == "owner"
    assert response.json()["plan"] == "free"


def test_duplicate_signup_is_rejected(client: TestClient) -> None:
    signup(client)
    response = client.post(
        "/api/auth/signup",
        json={
            "email": "OWNER@example.com",
            "password": "correct horse battery staple",
            "name": "Owner",
        },
    )
    assert response.status_code == 409


def test_invalid_login_uses_generic_error(client: TestClient) -> None:
    signup(client)
    client.post("/api/auth/logout", headers=csrf_headers(client))
    response = client.post(
        "/api/auth/login", json={"email": "owner@example.com", "password": "wrong password"}
    )
    assert response.status_code == 401
    assert response.json()["error"]["message"] == "Invalid email or password."


def test_logout_revokes_session(client: TestClient) -> None:
    signup(client)
    response = client.post("/api/auth/logout", headers=csrf_headers(client))
    assert response.status_code == 200
    assert client.get("/api/auth/me").status_code == 401


def test_authenticated_mutation_requires_csrf_token(client: TestClient) -> None:
    signup(client)
    response = client.patch("/api/workspace", json={"name": "Changed"})
    assert response.status_code == 403
