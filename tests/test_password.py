from fastapi.testclient import TestClient
from backend import api, passwords


def test_password_login_and_revocation(sessions, monkeypatch):
    monkeypatch.setattr(api, "Session", sessions)
    monkeypatch.setenv("APP_AUTH_MODE", "password")
    monkeypatch.setenv("APP_PASSWORD_HASH", passwords.encode("synthetic-only"))
    monkeypatch.setenv("APP_AUTH_TOKEN", "x" * 40)
    passwords.failures.clear()
    with TestClient(api.app) as c:
        assert (
            c.get(
                "/v1/tasks", headers={"Authorization": "Bearer " + "x" * 40}
            ).status_code
            == 403
        )
        assert c.post("/auth/login", json={"password": "wrong"}).status_code == 401
        result = c.post("/auth/login", json={"password": "synthetic-only"})
        result.raise_for_status()
        c.headers["Authorization"] = "Bearer " + result.json()["session"]
        assert c.get("/v1/tasks").status_code == 200
        assert c.post("/auth/logout").status_code == 200
        assert c.get("/v1/tasks").status_code == 403


def test_password_throttle(monkeypatch):
    monkeypatch.setenv("APP_AUTH_MODE", "password")
    monkeypatch.setenv("APP_PASSWORD_HASH", passwords.encode("synthetic-only"))
    passwords.failures.clear()
    try:
        with TestClient(api.app) as c:
            for _ in range(6):
                assert (
                    c.post("/auth/login", json={"password": "wrong"}).status_code == 401
                )
            assert c.post("/auth/login", json={"password": "wrong"}).status_code == 429
    finally:
        passwords.failures.clear()



def test_single_use_owner_reset(tmp_path, monkeypatch):
    from scripts.issue_password_link import issue
    path=tmp_path/"owner.db"
    code=issue(path)
    monkeypatch.setenv("VISION_PASSWORD_STATE",str(path))
    monkeypatch.setenv("APP_AUTH_MODE","password")
    monkeypatch.setenv("APP_PASSWORD_HASH",passwords.encode("old phrase"))
    with TestClient(api.app) as client:
        token=client.post("/auth/login",json={"password":"old phrase"}).json()["session"]
        data={"password":"a new test phrase here","code":code}
        assert client.post("/auth/new-password",json={**data,"code":"x"*43}).status_code==403
        client.post("/auth/new-password",json=data).raise_for_status()
        assert not passwords.valid_session(token)
        assert client.post("/auth/new-password",json=data).status_code==403
        assert client.post("/auth/login",json={"password":"old phrase"}).status_code==401
        client.post("/auth/login",json={"password":data["password"]}).raise_for_status()
        old_code=issue(path)
        with passwords.recovery_db() as db:
            db.execute("UPDATE owner SET expires=0")
        assert client.post("/auth/new-password",json={**data,"code":old_code}).status_code==403


def test_remember_this_device(sessions, monkeypatch):
    from backend import db
    monkeypatch.setattr(api, "Session", sessions)
    monkeypatch.setattr(db, "Session", sessions)
    monkeypatch.setenv("APP_AUTH_MODE", "password")
    monkeypatch.setenv("APP_PASSWORD_HASH", passwords.encode("test device"))
    passwords.failures.clear()
    marker = {"Authorization": "Bearer " + passwords.COOKIE_MARKER}
    with TestClient(api.app, base_url="https://testserver") as client:
        r = client.post("/auth/login", json={"password": "test device", "remember": True})
        assert r.json()["session"] == passwords.COOKIE_MARKER
        cookie = r.headers["set-cookie"].lower()
        assert all(flag in cookie for flag in ("secure", "httponly", "samesite=strict", "max-age=2592000"))
        saved = client.cookies.get(passwords.COOKIE)
    with TestClient(api.app, base_url="https://testserver") as reopened:
        assert reopened.get("/v1/tasks", headers=marker).status_code == 403
        reopened.cookies.set(passwords.COOKIE, saved)
        assert reopened.get("/auth/mode").json()["remembered"]
        assert reopened.get("/v1/tasks", headers=marker).is_success
        assert reopened.get("/v1/tasks").status_code in (401, 403)
        assert reopened.post("/auth/logout", headers=marker).is_success
        reopened.cookies.set(passwords.COOKIE, saved)
        assert not reopened.get("/auth/mode").json()["remembered"]
        assert reopened.get("/v1/tasks", headers=marker).status_code == 403
