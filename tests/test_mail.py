import httpx, pytest
from datetime import datetime, timezone
from integrations.mail import graph, gmail_item
from integrations.oauth import start, finish
from cryptography.fernet import Fernet
from backend.db import Account
import base64


def test_graph_foreign_next():
    def mock(req):
        return httpx.Response(
            200, json={"value": [], "@odata.nextLink": "https://elsewhere.invalid/"}
        )

    with (
        httpx.Client(transport=httpx.MockTransport(mock)) as c,
        pytest.raises(ValueError),
    ):
        list(graph(c, {}, datetime.now(timezone.utc)))


def test_mime():
    raw = base64.urlsafe_b64encode(
        b"From: demo@example.invalid\nContent-Type: text/html\n\n<p>Hallo</p><script>foo</script>"
    ).decode()
    assert gmail_item(dict(id="1", internalDate="1000", raw=raw))[1] == "Hallo"


def test_oauth_state(sessions, monkeypatch):
    monkeypatch.setenv("TOKEN_ENCRYPTION_KEY", Fernet.generate_key().decode())
    monkeypatch.setenv("APP_BASE_URL", "http://127.0.0.1:8765")
    monkeypatch.setenv("GOOGLE_OAUTH_CLIENT_ID", "fake")
    with sessions.begin() as db:
        a = db.get(Account, "a")
        a.provider = "gmail"
        assert "code_challenge_method=S256" in start(db, a)
        db.flush()
        with pytest.raises(ValueError):
            finish(db, a, "wrong", "unused")


def test_register_mailbox_is_disconnected(sessions, monkeypatch):
    from backend import api
    from backend.db import Account
    from fastapi.testclient import TestClient

    monkeypatch.setattr(api, "Session", sessions)
    monkeypatch.setenv("APP_AUTH_TOKEN", "t" * 40)
    monkeypatch.delenv("GOOGLE_OAUTH_CLIENT_ID", raising=False)
    with TestClient(api.app, headers={"Authorization": "Bearer " + "t" * 40}) as c:
        data = {
            "email": "test@example.invalid",
            "provider": "gmail",
            "context": "private",
        }
        response = c.post("/v1/accounts/mailbox", json=data)
        assert response.status_code == 200
        assert c.post("/v1/accounts/mailbox", json=data).status_code == 409
        identity = response.json()["id"]
        assert c.post("/v1/accounts/" + identity + "/oauth").status_code == 409
        with sessions() as db:
            assert not db.get(Account, identity).settings["read_enabled"]
