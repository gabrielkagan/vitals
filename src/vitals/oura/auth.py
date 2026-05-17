"""Oura OAuth2 authorization-code flow.

One-time interactive flow: opens browser, captures the auth code on a localhost
callback, exchanges for tokens, persists in SQLite. After that, `get_access_token`
refreshes silently when needed.

Register your app at https://cloud.ouraring.com/oauth/applications with
redirect URI http://localhost:8765/callback.
"""
from __future__ import annotations

import os
import secrets
import threading
import time
import urllib.parse
import webbrowser
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, HTTPServer

import httpx
from dotenv import load_dotenv

from vitals.db import connect

AUTH_URL = "https://cloud.ouraring.com/oauth/authorize"
TOKEN_URL = "https://api.ouraring.com/oauth/token"
SCOPES = "email personal daily heartrate workout tag session spo2 ring_configuration heart_health stress"


def _redirect_uri() -> str:
    return os.environ.get("OURA_REDIRECT_URI", "http://localhost:8765/callback")


def _client_creds() -> tuple[str, str]:
    load_dotenv()
    cid = os.environ.get("OURA_CLIENT_ID")
    secret = os.environ.get("OURA_CLIENT_SECRET")
    if not cid or not secret:
        raise RuntimeError(
            "OURA_CLIENT_ID and OURA_CLIENT_SECRET must be set in .env. "
            "Register an app at https://cloud.ouraring.com/oauth/applications."
        )
    return cid, secret


class _CallbackHandler(BaseHTTPRequestHandler):
    code: str | None = None
    state: str | None = None
    expected_state: str = ""

    def do_GET(self):  # noqa: N802
        parsed = urllib.parse.urlparse(self.path)
        if parsed.path != "/callback":
            self.send_response(404)
            self.end_headers()
            return
        qs = urllib.parse.parse_qs(parsed.query)
        _CallbackHandler.code = qs.get("code", [None])[0]
        _CallbackHandler.state = qs.get("state", [None])[0]
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.end_headers()
        ok = _CallbackHandler.state == _CallbackHandler.expected_state and _CallbackHandler.code
        msg = "Oura linked. You can close this tab." if ok else "OAuth state mismatch — try again."
        self.wfile.write(f"<html><body><h2>{msg}</h2></body></html>".encode())

    def log_message(self, *_):  # silence default stderr logging
        pass


def run_oauth_flow() -> None:
    """Open browser, capture auth code on localhost, exchange for tokens, persist."""
    cid, secret = _client_creds()
    redirect = _redirect_uri()
    parsed = urllib.parse.urlparse(redirect)
    port = parsed.port or 8765

    state = secrets.token_urlsafe(16)
    _CallbackHandler.expected_state = state
    _CallbackHandler.code = None
    _CallbackHandler.state = None

    server = HTTPServer(("127.0.0.1", port), _CallbackHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()

    params = {
        "response_type": "code",
        "client_id": cid,
        "redirect_uri": redirect,
        "scope": SCOPES,
        "state": state,
    }
    url = f"{AUTH_URL}?{urllib.parse.urlencode(params)}"
    print(f"Opening browser for Oura authorization...\nIf it doesn't open: {url}")
    webbrowser.open(url)

    deadline = time.time() + 180
    while _CallbackHandler.code is None and time.time() < deadline:
        time.sleep(0.2)
    server.shutdown()

    if _CallbackHandler.code is None:
        raise RuntimeError("Timed out waiting for Oura OAuth callback.")
    if _CallbackHandler.state != state:
        raise RuntimeError("OAuth state mismatch — possible CSRF.")

    resp = httpx.post(
        TOKEN_URL,
        data={
            "grant_type": "authorization_code",
            "code": _CallbackHandler.code,
            "redirect_uri": redirect,
            "client_id": cid,
            "client_secret": secret,
        },
        timeout=30,
    )
    resp.raise_for_status()
    _persist_token(resp.json())
    print("Oura linked successfully. Token persisted to the local DB.")


def _persist_token(token: dict) -> None:
    expires_at = datetime.now(timezone.utc) + timedelta(seconds=int(token.get("expires_in", 3600)))
    with connect() as conn:
        conn.execute(
            """
            INSERT INTO oauth_token(provider, access_token, refresh_token, expires_at, scope, updated_at)
            VALUES ('oura', ?, ?, ?, ?, CURRENT_TIMESTAMP)
            ON CONFLICT(provider) DO UPDATE SET
                access_token=excluded.access_token,
                refresh_token=excluded.refresh_token,
                expires_at=excluded.expires_at,
                scope=excluded.scope,
                updated_at=CURRENT_TIMESTAMP
            """,
            (
                token["access_token"],
                token.get("refresh_token"),
                expires_at.isoformat(),
                token.get("scope", ""),
            ),
        )


def _load_token() -> dict | None:
    with connect(readonly=True) as conn:
        row = conn.execute(
            "SELECT access_token, refresh_token, expires_at FROM oauth_token WHERE provider='oura'"
        ).fetchone()
    return dict(row) if row else None


def _refresh(refresh_token: str) -> dict:
    cid, secret = _client_creds()
    resp = httpx.post(
        TOKEN_URL,
        data={
            "grant_type": "refresh_token",
            "refresh_token": refresh_token,
            "client_id": cid,
            "client_secret": secret,
        },
        timeout=30,
    )
    resp.raise_for_status()
    payload = resp.json()
    _persist_token(payload)
    return payload


def get_access_token() -> str:
    """Return a valid Oura access token, refreshing if needed."""
    tok = _load_token()
    if not tok:
        raise RuntimeError("No Oura token on disk. Run `vitals oura-auth` first.")
    expires = datetime.fromisoformat(tok["expires_at"])
    if expires.tzinfo is None:
        expires = expires.replace(tzinfo=timezone.utc)
    if expires - datetime.now(timezone.utc) < timedelta(minutes=5):
        if not tok.get("refresh_token"):
            raise RuntimeError("Token expired and no refresh_token. Re-run `vitals oura-auth`.")
        tok = _refresh(tok["refresh_token"])
    return tok["access_token"]
