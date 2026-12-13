from __future__ import annotations

import secrets
import time

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from core import settings_store as ss
from server.adapters.auth import google as g
from core.config import Settings

router = APIRouter(prefix="/auth", tags=["auth"])


def _creds() -> tuple[str, str]:
    s = ss.load_secrets()
    return s.get("google_client_id", ""), s.get("google_client_secret", "")


@router.get("/login")
def login(request: Request):
    st = Settings.load()
    if st.auth != "google":
        return RedirectResponse("/")
    cid, _ = _creds()
    if not cid:
        raise HTTPException(400, "Google 클라이언트 ID 가 설정되지 않았습니다(환경설정).")
    redirect = str(request.url_for("callback"))
    return RedirectResponse(g.login_url(cid, redirect, secrets.token_urlsafe(12)))


@router.get("/callback", name="callback")
def callback(request: Request, code: str = "", state: str = ""):
    st = Settings.load()
    cid, csec = _creds()
    if not (code and cid and csec):
        raise HTTPException(400, "로그인 정보가 부족합니다.")
    try:
        claims = g.exchange(code, cid, csec, str(request.url_for("callback")))
    except Exception as e:
        raise HTTPException(502, f"토큰 교환 실패: {e}")
    email = (claims.get("email") or "").lower()
    domain = (st.allowed_domain or "").lower().strip()
    if not claims.get("email_verified"):
        raise HTTPException(403, "이메일이 확인되지 않은 계정입니다.")
    if domain and not email.endswith("@" + domain):
        raise HTTPException(403, f"허용된 도메인({domain}) 계정만 사용할 수 있습니다.")
    token = g.sign({"email": email, "name": claims.get("name", ""),
                    "exp": time.time() + g.MAX_AGE})
    resp = RedirectResponse("/")
    resp.set_cookie(g.COOKIE, token, httponly=True, samesite="lax", max_age=g.MAX_AGE)
    return resp


@router.get("/logout")
def logout():
    resp = RedirectResponse("/")
    resp.delete_cookie(g.COOKIE)
    return resp


@router.get("/me")
def me(request: Request):
    st = Settings.load()
    if st.auth != "google":
        return {"ok": True, "auth": "none", "user": None}
    user = g.verify(request.cookies.get(g.COOKIE, "") or "")
    return {"ok": True, "auth": "google", "user": user,
            "allowed_domain": st.allowed_domain or None}
