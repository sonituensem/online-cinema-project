from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from cinema.models.accounts import EmailToken, LoginSession, OutboundEmail, Role, User
from cinema.models.base import utcnow
from cinema.worker import celery, cleanup_tokens, deliver_email
from main import app

PASSWORD = "Example-Pass123"
NEW_PASSWORD = "Another-Pass321"
EMAIL = "person@example.com"


def last_token() -> str:
    with Session(app.state.engine) as db:
        body = db.scalar(select(OutboundEmail.body).order_by(OutboundEmail.id.desc()))
    return body.split("#token=")[1].strip()


def register(client, email=EMAIL, password=PASSWORD):
    return client.post("/accounts/register", json={"email": email, "password": password})


def login(client, email=EMAIL, password=PASSWORD):
    return client.post("/accounts/login", json={"email": email, "password": password})


def headers(pair):
    return {"Authorization": f"Bearer {pair['access_token']}"}


def test_account_activation_and_session_revocation(client):
    assert register(client, password="weak").status_code == 422
    assert register(client).json()["active"] is False
    assert register(client, "PERSON@example.com").status_code == 409
    assert login(client).status_code == 401
    raw = last_token()
    assert client.get("/accounts/email/activate").status_code == 200
    assert client.post("/accounts/activate", json={"token": raw}).status_code == 204
    assert client.post("/accounts/activate", json={"token": raw}).status_code == 400
    pair = login(client).json()
    second = login(client).json()
    assert second["refresh_token"] != pair["refresh_token"]
    assert client.get("/accounts/me", headers=headers(pair)).json()["role"] == "user"
    assert client.post("/accounts/refresh", json={"token": pair["access_token"]}).status_code == 401
    new_access = client.post("/accounts/refresh", json={"token": pair["refresh_token"]}).json()
    assert new_access["access_token"] != pair["access_token"]
    assert client.post("/accounts/logout", headers=headers(pair)).status_code == 204
    assert client.get("/accounts/me", headers=headers(new_access)).status_code == 401
    assert client.post("/accounts/refresh", json={"token": pair["refresh_token"]}).status_code == 401
    assert client.get("/accounts/me", headers=headers(second)).status_code == 200


def test_resend_after_expiry_and_periodic_cleanup(client):
    register(client)
    previous = last_token()
    assert client.post("/accounts/resend-activation", json={"email": EMAIL}).status_code == 202
    assert last_token() == previous
    with Session(app.state.engine) as db, db.begin():
        db.scalar(select(EmailToken)).expires_at = utcnow() - timedelta(seconds=1)
        db.add(LoginSession(
            id="expired", user_id=1, refresh_digest="0" * 64,
            expires_at=utcnow() - timedelta(seconds=1),
        ))
    assert client.post("/accounts/activate", json={"token": previous}).status_code == 400
    assert celery.conf.beat_schedule["delete-expired-tokens"]["task"] == cleanup_tokens.name
    assert cleanup_tokens() == 2
    assert client.post("/accounts/resend-activation", json={"email": EMAIL}).status_code == 202
    assert last_token() != previous
    assert client.post("/accounts/activate", json={"token": last_token()}).status_code == 204


def test_password_change_and_reset(client):
    register(client)
    client.post("/accounts/activate", json={"token": last_token()})
    auth = headers(login(client).json())
    api = "/accounts/password"
    assert client.post(api, headers=auth, json={
        "old_password": "wrong", "new_password": NEW_PASSWORD,
    }).status_code == 400
    assert client.post(api, headers=auth, json={
        "old_password": PASSWORD, "new_password": NEW_PASSWORD,
    }).status_code == 204
    assert client.get("/accounts/me", headers=auth).status_code == 401
    assert login(client).status_code == 401
    assert login(client, password=NEW_PASSWORD).status_code == 200
    assert client.post("/accounts/forgot-password", json={"email": "unknown@example.com"}).status_code == 202
    assert client.post("/accounts/forgot-password", json={"email": EMAIL}).status_code == 202
    reset = last_token()
    assert client.get("/accounts/email/reset-password").status_code == 200
    assert client.post("/accounts/reset-password", json={"token": reset, "new_password": PASSWORD}).status_code == 204
    assert client.post("/accounts/reset-password", json={"token": reset, "new_password": PASSWORD}).status_code == 400
    assert login(client).status_code == 200


def test_roles_and_manual_activation(client):
    user = register(client).json()
    admin_email = "admin@example.com"
    admin = register(client, admin_email).json()
    with Session(app.state.engine) as db, db.begin():
        account = db.get(User, admin["id"])
        account.active = True
        account.role = Role.ADMIN
    auth = headers(login(client, admin_email).json())
    target = f"/accounts/users/{user['id']}"
    assert client.post(f"{target}/activate", headers=auth).status_code == 204
    user_auth = headers(login(client).json())
    assert client.patch(f"{target}/role", json={"role": "admin"}, headers=user_auth).status_code == 403
    assert client.patch(f"{target}/role", json={"role": "moderator"}, headers=auth).json()["role"] == "moderator"
    assert client.get("/accounts/me", headers=user_auth).json()["role"] == "moderator"


def test_email_outbox_retries(client, monkeypatch):
    register(client)

    def unavailable(*args):
        raise OSError("SMTP unavailable")

    monkeypatch.setattr("cinema.worker.send_email", unavailable)
    assert deliver_email() == 0
    with Session(app.state.engine) as db, db.begin():
        message = db.scalar(select(OutboundEmail))
        assert message.attempts == 1
        message.next_attempt_at = utcnow()
    sent = []
    monkeypatch.setattr("cinema.worker.send_email", lambda *args: sent.append(args))
    assert deliver_email() == 1
    assert sent[0][0] == EMAIL
    assert "#token=" in sent[0][2]
    assert deliver_email() == 0
