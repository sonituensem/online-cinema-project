import pytest
from sqlalchemy.engine import make_url

from cinema import admin, demo
from cinema.database import database_url


def test_local_admin_and_seed_commands(client, monkeypatch):
    answers = iter(["bootstrap@example.com", "bootstrap@example.com"])
    monkeypatch.setattr("builtins.input", lambda _: next(answers))
    monkeypatch.setattr(admin, "getpass", lambda _: "Bootstrap-Password123")
    admin.main()
    with pytest.raises(SystemExit, match="Email|email"):
        admin.main()
    demo.main()
    demo.main()
    result = client.get("/movies", params={"q": "Bright Horizon"}).json()
    assert result["total"] == 1
    auth = client.post("/accounts/login", json={
        "email": "bootstrap@example.com", "password": "Bootstrap-Password123",
    }).json()
    profile = client.get("/accounts/me", headers={"Authorization": f"Bearer {auth['access_token']}"})
    assert profile.json()["role"] == "admin"
    assert client.get("/health").json() == {"status": "ok"}


def test_postgres_url_quotes_special_characters(monkeypatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setenv("POSTGRES_HOST", "database")
    monkeypatch.setenv("POSTGRES_PASSWORD", "with@more:/characters")
    result = make_url(database_url())
    assert (result.host, result.database, result.password) == ("database", "cinema", "with@more:/characters")
