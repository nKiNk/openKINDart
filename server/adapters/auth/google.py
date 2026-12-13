from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import time
import urllib.parse
import urllib.request

AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
COOKIE = "kindart_session"
MAX_AGE = 8 * 3600


def _secret() -> bytes:
    s = os.environ.get("KINDART_SESSION_SECRET") or ""
    if not s:
        from core.config import home
        p = home() / "session.key"
        if not p.exists():
            p.write_bytes(base64.urlsafe_b64encode(os.urandom(32)))
            try:
                os.chmod(p, 0o600)
            except Exception:
                pass
        s = p.read_text().strip()
    return s.encode()


def sign(payload: dict) -> str:
    body = base64.urlsafe_b64encode(json.dumps(payload).encode()).decode().rstrip("=")
    mac = hmac.new(_secret(), body.encode(), hashlib.sha256).hexdigest()[:32]
    return f"{body}.{mac}"


def verify(token: str) -> dict | None:
    try:
        body, mac = token.split(".", 1)
        exp = hmac.new(_secret(), body.encode(), hashlib.sha256).hexdigest()[:32]
        if not hmac.compare_digest(mac, exp):
            return None
        pad = "=" * (-len(body) % 4)
        data = json.loads(base64.urlsafe_b64decode(body + pad))
        if data.get("exp", 0) < time.time():
            return None
        return data
    except Exception:
        return None


def login_url(client_id: str, redirect_uri: str, state: str) -> str:
    q = {"client_id": client_id, "redirect_uri": redirect_uri, "response_type": "code",
         "scope": "openid email profile", "state": state,
         "access_type": "online", "prompt": "select_account"}
    return AUTH_URL + "?" + urllib.parse.urlencode(q)


def exchange(code: str, client_id: str, client_secret: str, redirect_uri: str) -> dict:
    body = urllib.parse.urlencode({
        "code": code, "client_id": client_id, "client_secret": client_secret,
        "redirect_uri": redirect_uri, "grant_type": "authorization_code"}).encode()
    req = urllib.request.Request(TOKEN_URL, data=body, method="POST")
    with urllib.request.urlopen(req, timeout=20) as r:
        tok = json.loads(r.read().decode())
    idt = tok.get("id_token") or ""
    parts = idt.split(".")
    if len(parts) < 2:
        raise RuntimeError("id_token 형식 오류")
    pad = "=" * (-len(parts[1]) % 4)
    return json.loads(base64.urlsafe_b64decode(parts[1] + pad))
