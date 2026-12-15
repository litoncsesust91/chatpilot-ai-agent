from fastapi.testclient import TestClient


def test_mobile_signup_uses_bearer_session_for_api_writes(client: TestClient) -> None:
    response = client.post(
        "/api/mobile/auth/signup",
        json={
            "email": "mobile-owner@example.com",
            "password": "correct horse battery staple",
            "name": "Mobile Owner",
            "workspace_name": "Mobile Shop",
        },
    )

    assert response.status_code == 201
    assert "set-cookie" not in response.headers
    session = response.json()
    assert session["token_type"] == "bearer"
    assert session["expires_in"] == 14 * 24 * 60 * 60
    token = session["access_token"]
    headers = {"Authorization": f"Bearer {token}"}

    current = client.get("/api/auth/me", headers=headers)
    assert current.status_code == 200
    assert current.json()["user"]["email"] == "mobile-owner@example.com"

    faq = client.post(
        "/api/faqs",
        headers=headers,
        json={"question": "What are your hours?", "answer": "We are open weekdays."},
    )
    assert faq.status_code == 201

    logout = client.post("/api/mobile/auth/logout", headers=headers)
    assert logout.status_code == 200
    assert client.get("/api/auth/me", headers=headers).status_code == 401


def test_mobile_login_returns_a_valid_bearer_session(client: TestClient) -> None:
    signup = client.post(
        "/api/mobile/auth/signup",
        json={
            "email": "mobile-login@example.com",
            "password": "correct horse battery staple",
            "name": "Mobile User",
            "workspace_name": "Login Workspace",
        },
    )
    assert signup.status_code == 201

    login = client.post(
        "/api/mobile/auth/login",
        json={"email": "mobile-login@example.com", "password": "correct horse battery staple"},
    )
    assert login.status_code == 200
    assert "set-cookie" not in login.headers
    token = login.json()["access_token"]
    current = client.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert current.status_code == 200


def test_mobile_auth_rejects_invalid_bearer_token(client: TestClient) -> None:
    response = client.get("/api/auth/me", headers={"Authorization": "Bearer invalid-token"})
    assert response.status_code == 401
