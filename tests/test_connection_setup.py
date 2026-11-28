from cryptography.fernet import Fernet
from fastapi.testclient import TestClient
from sqlalchemy import select
from backend import api
from backend.db import Account, Secret


def test_owner_setup_disconnect_and_secret_redaction(sessions, monkeypatch):
    monkeypatch.setattr(api, "Session", sessions)
    monkeypatch.setenv("TOKEN_ENCRYPTION_KEY", Fernet.generate_key().decode())
    monkeypatch.setenv("APP_BASE_URL", "https://vision.test")
    monkeypatch.setenv("APP_AUTH_MODE", "bearer")
    monkeypatch.setenv("APP_AUTH_TOKEN", "x" * 40)
    monkeypatch.delenv("GOOGLE_OAUTH_CLIENT_ID", raising=False)
    with TestClient(api.app) as client:
        assert client.get("/v1/agenda").status_code in (401,403)
        client.headers["Authorization"] = "Bearer " + "x" * 40
        data = {"email":"test@example.invalid","context":"private","provider":"gmail"}
        assert client.post("/v1/accounts/mailbox",json=data,headers={"Origin":"https://foreign.test"}).status_code == 403
        account = client.post("/v1/accounts/mailbox",json=data).json()["id"]
        route = "/v1/accounts/"+account
        secret = "only-for-test"
        invalid = client.put(route+"/oauth-client",json={"client_secret":secret})
        assert invalid.status_code == 422 and secret not in invalid.text
        client.put(route+"/oauth-client",json={"client_id":"web-client", "client_secret":secret}).raise_for_status()
        assert secret not in client.get("/v1/accounts").text
        assert "code_challenge=" in client.post(route+"/oauth").json()["url"]
        with sessions() as db:
            assert all(secret not in str(s.payload) for s in db.scalars(select(Secret)))
        client.post(route+"/disconnect").raise_for_status()
        with sessions() as db:
            assert not db.scalars(select(Secret)).all()
            assert not db.get(Account,account).settings["read_enabled"]
