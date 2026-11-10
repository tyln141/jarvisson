"""YouTube OAuth (loopback + PKCE) and Data/Analytics API client.

All network I/O goes through an injectable ``http`` callable so everything is
testable with mocks; no real account is touched by tests.  The default
transport is ``requests``.  Uploads are created ``private`` unless the draft
says otherwise, and are only reachable through the critical-risk publish tool.
"""

from __future__ import annotations

import base64
import hashlib
import http.server
import json
import secrets
import threading
import urllib.parse
from pathlib import Path
from typing import Callable

AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
UPLOAD_URL = "https://www.googleapis.com/upload/youtube/v3/videos"
ANALYTICS_URL = "https://youtubeanalytics.googleapis.com/v2/reports"
SCOPES = ("https://www.googleapis.com/auth/youtube.upload", "https://www.googleapis.com/auth/yt-analytics.readonly")

Http = Callable[..., dict]  # (method, url, *, headers, params, data, json) -> {"status", "headers", "json"|"text"}


class YouTubeError(RuntimeError):
    pass


def default_http(method: str, url: str, **kw) -> dict:
    import requests
    resp = requests.request(method, url, timeout=60, **kw)
    try:
        body = resp.json()
    except ValueError:
        body = None
    return {"status": resp.status_code, "headers": dict(resp.headers), "json": body, "text": resp.text[:500]}


# ── PKCE ────────────────────────────────────────────────────────────────────
def generate_pkce() -> tuple[str, str]:
    verifier = base64.urlsafe_b64encode(secrets.token_bytes(48)).rstrip(b"=").decode()
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    return verifier, challenge


def build_auth_url(client_id: str, redirect_uri: str, challenge: str, state: str, scopes=SCOPES) -> str:
    query = {"client_id": client_id, "redirect_uri": redirect_uri, "response_type": "code", "scope": " ".join(scopes),
             "code_challenge": challenge, "code_challenge_method": "S256", "state": state,
             "access_type": "offline", "prompt": "consent"}
    return AUTH_URL + "?" + urllib.parse.urlencode(query)


class _Catcher(http.server.BaseHTTPRequestHandler):
    result: dict = {}

    def do_GET(self):  # noqa: N802
        params = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
        self.server.captured = {k: v[0] for k, v in params.items()}  # type: ignore[attr-defined]
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.end_headers()
        self.wfile.write("<html><body>JARVIS: yetkilendirme alındı, bu sekmeyi kapatabilirsiniz.</body></html>".encode())

    def log_message(self, *a):  # silence
        pass


class LoopbackServer:
    """Binds 127.0.0.1 only, on an ephemeral port; one request then done."""

    def __init__(self) -> None:
        self.server = http.server.HTTPServer(("127.0.0.1", 0), _Catcher)
        self.server.captured = None  # type: ignore[attr-defined]
        self.server.timeout = 0.2
        self.port = self.server.server_address[1]

    @property
    def redirect_uri(self) -> str:
        return f"http://127.0.0.1:{self.port}/"

    def wait(self, expected_state: str, timeout: float = 180) -> str:
        import time
        end = time.monotonic() + timeout
        try:
            while time.monotonic() < end and self.server.captured is None:  # type: ignore[attr-defined]
                self.server.handle_request()
        finally:
            self.server.server_close()
        got = self.server.captured  # type: ignore[attr-defined]
        if not got:
            raise YouTubeError("Yetkilendirme zaman aşımına uğradı.")
        if got.get("state") != expected_state:
            raise YouTubeError("Yetkilendirme durumu (state) eşleşmedi; reddedildi.")
        if "error" in got:
            raise YouTubeError(f"Yetkilendirme reddedildi: {got['error']}")
        return got.get("code", "")


def exchange_code(client_id: str, client_secret: str, code: str, verifier: str, redirect_uri: str,
                  http: Http = default_http) -> dict:
    data = {"client_id": client_id, "code": code, "code_verifier": verifier, "redirect_uri": redirect_uri,
            "grant_type": "authorization_code"}
    if client_secret:
        data["client_secret"] = client_secret
    resp = http("POST", TOKEN_URL, data=data)
    if resp["status"] != 200 or not resp.get("json"):
        raise YouTubeError(f"Token alınamadı ({resp['status']}).")
    return resp["json"]


def refresh_access_token(client_id: str, client_secret: str, refresh_token: str, http: Http = default_http) -> str:
    data = {"client_id": client_id, "refresh_token": refresh_token, "grant_type": "refresh_token"}
    if client_secret:
        data["client_secret"] = client_secret
    resp = http("POST", TOKEN_URL, data=data)
    if resp["status"] != 200 or not (resp.get("json") or {}).get("access_token"):
        raise YouTubeError(f"Token yenilenemedi ({resp['status']}).")
    return resp["json"]["access_token"]


# ── API client ──────────────────────────────────────────────────────────────
class YouTubeClient:
    def __init__(self, access_token_provider: Callable[[], str], http: Http = default_http) -> None:
        self._token, self._http = access_token_provider, http

    def _auth(self) -> dict:
        return {"Authorization": f"Bearer {self._token()}"}

    def upload(self, video: Path, *, title: str, description: str, tags: list[str], privacy: str = "private") -> str:
        if privacy not in ("private", "unlisted", "public"):
            raise YouTubeError("Geçersiz gizlilik.")
        body = {"snippet": {"title": title, "description": description, "tags": tags, "categoryId": "22"},
                "status": {"privacyStatus": privacy, "selfDeclaredMadeForKids": False}}
        init = self._http("POST", UPLOAD_URL, headers={**self._auth(), "X-Upload-Content-Type": "video/*"},
                          params={"uploadType": "resumable", "part": "snippet,status"}, json=body)
        location = {k.lower(): v for k, v in init.get("headers", {}).items()}.get("location")
        if init["status"] != 200 or not location:
            raise YouTubeError(f"Yükleme başlatılamadı ({init['status']}).")
        with open(video, "rb") as handle:
            done = self._http("PUT", location, headers=self._auth(), data=handle)
        if done["status"] not in (200, 201) or not (done.get("json") or {}).get("id"):
            raise YouTubeError(f"Yükleme başarısız ({done['status']}).")
        return done["json"]["id"]

    def analytics(self, start: str, end: str, metrics: str = "views,estimatedMinutesWatched,subscribersGained") -> dict:
        resp = self._http("GET", ANALYTICS_URL, headers=self._auth(),
                          params={"ids": "channel==MINE", "startDate": start, "endDate": end, "metrics": metrics})
        if resp["status"] != 200:
            raise YouTubeError(f"Analytics alınamadı ({resp['status']}).")
        return resp["json"] or {}
