"""Optional invitation gate in front of both the dashboard and its API."""

import hashlib
import hmac
import json
import os
import re

from starlette.responses import FileResponse, JSONResponse, Response

COOKIE = "__Host-vision-entry"


def install(app, static):
    token = os.getenv("VISION_PRIVATE_LINK")
    if not token:
        if os.getenv("VISION_REQUIRE_PRIVATE_LINK") == "1":
            raise RuntimeError("Privater Vision-Link fehlt.")
        return
    if not re.fullmatch(r"[a-zA-Z0-9_-]{43,128}", token):
        raise ValueError("Ungültiger privater Vision-Link.")
    entry = "/v/" + token
    grant = hmac.new(token.encode(), b"vision-browser-access-v1", hashlib.sha256).hexdigest()
    manifest = json.loads((static / "manifest.webmanifest").read_text())
    manifest["start_url"] = entry

    @app.middleware("http")
    async def require_link(request, call_next):
        path = request.url.path
        if request.method in {"GET", "HEAD"} and hmac.compare_digest(path.encode(), entry.encode()):
            response = FileResponse(static / "index.html", media_type="text/html")
            response.set_cookie(COOKIE, grant, secure=True, httponly=True, samesite="lax", path="/")
        elif path in {"/", "/index.html"} or not hmac.compare_digest(
            request.cookies.get(COOKIE, "").encode(), grant.encode()
        ):
            response = Response(status_code=404)
        elif path == "/manifest.webmanifest" and request.method in {"GET", "HEAD"}:
            response = JSONResponse(manifest, media_type="application/manifest+json")
        else:
            return await call_next(request)
        response.headers.update({
            "Cache-Control": "private, no-store",
            "Referrer-Policy": "no-referrer",
            "X-Robots-Tag": "noindex, nofollow, noarchive",
        })
        return response
