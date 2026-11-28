from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.private_link import install


def test_invitation_and_home_screen(monkeypatch, tmp_path):
    token = "a" * 43
    monkeypatch.setenv("VISION_PRIVATE_LINK", token)
    (tmp_path / "index.html").write_text("Vision")
    (tmp_path / "manifest.webmanifest").write_text('{"start_url":"/"}')
    app = FastAPI()
    install(app, tmp_path)
    with TestClient(app, base_url="https://testserver") as browser:
        for path in ["/", "/index.html", "/ready", "/auth/login", "/manifest.webmanifest", "/v/incorrect"]:
            assert browser.get(path).status_code == 404
        entry = "/v/" + token
        response = browser.get(entry)
        assert response.text == "Vision"
        assert "HttpOnly" in response.headers["set-cookie"]
        assert browser.get("/").status_code == 404
        assert browser.get("/manifest.webmanifest").json()["start_url"] == entry
        browser.cookies.clear()
        assert browser.get(entry).status_code == 200
