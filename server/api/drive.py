from __future__ import annotations

import json
import mimetypes
import time
import urllib.parse
import urllib.request
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse

from core import settings_store as ss
from server.api.works import _load, _save
from core.config import Settings

router = APIRouter(tags=["drive"])

SCOPE = "https://www.googleapis.com/auth/drive.file"
UPLOAD = "https://www.googleapis.com/upload/drive/v3/files"


def _token() -> str:
    return (ss.load_secrets().get("google_drive_token") or "").strip()


def _need_connect() -> JSONResponse:
    return JSONResponse(status_code=428, content={
        "need_connect": True, "connect_url": "/api/drive/connect",
        "detail": "Drive 권한이 연결되지 않았습니다 — 한 번만 동의하면 됩니다."})


@router.get("/api/drive/status")
def drive_status():
    st = Settings.load()
    return {"ok": True, "enabled": bool(_token()),
            "auth_mode": st.auth,
            "folder_id": (ss.load_secrets().get("google_drive_folder") or "") or None,
            "note": "로컬 파일이 정본입니다 — Drive 는 공유용 미러입니다."}


@router.get("/api/drive/connect")
def drive_connect(request: Request):
    st = Settings.load()
    if st.auth != "google":
        raise HTTPException(400, "Drive 동기화는 Google 로그인(auth=google)을 켠 뒤 사용할 수 있습니다.")
    cid = ss.load_secrets().get("google_client_id", "")
    if not cid:
        raise HTTPException(400, "Google 클라이언트 ID 가 필요합니다(환경설정).")
    q = {"client_id": cid, "redirect_uri": str(request.url_for("drive_callback")),
         "response_type": "code", "scope": SCOPE,
         "access_type": "offline", "prompt": "consent"}
    return {"ok": True, "url": "https://accounts.google.com/o/oauth2/v2/auth?"
            + urllib.parse.urlencode(q)}


@router.get("/api/drive/callback", name="drive_callback")
def drive_callback(request: Request, code: str = ""):
    sec = ss.load_secrets()
    cid, csec = sec.get("google_client_id", ""), sec.get("google_client_secret", "")
    if not (code and cid and csec):
        raise HTTPException(400, "연결 정보가 부족합니다.")
    body = urllib.parse.urlencode({
        "code": code, "client_id": cid, "client_secret": csec,
        "redirect_uri": str(request.url_for("drive_callback")),
        "grant_type": "authorization_code"}).encode()
    try:
        with urllib.request.urlopen(
                urllib.request.Request("https://oauth2.googleapis.com/token",
                                       data=body, method="POST"), timeout=20) as r:
            tok = json.loads(r.read().decode())
    except Exception as e:
        raise HTTPException(502, f"토큰 교환 실패: {e}")
    if not tok.get("access_token"):
        raise HTTPException(502, "액세스 토큰을 받지 못했습니다.")
    ss.save_secrets({"google_drive_token": tok["access_token"]})
    return {"ok": True, "connected": True}


@router.post("/api/works/{tid}/drive-push")
def drive_push(tid: str):
    token = _token()
    if not token:
        return _need_connect()
    work = _load(tid)
    folder = (ss.load_secrets().get("google_drive_folder") or "").strip()
    sent, failed = [], []
    for f in sorted(Path(work["dir"]).rglob("*")):
        if not f.is_file() or f.name.startswith("."):
            continue
        meta = {"name": f.name}
        if folder:
            meta["parents"] = [folder]
        ctype = mimetypes.guess_type(f.name)[0] or "application/octet-stream"
        boundary = "kindart" + str(time.time_ns())
        body = (f"--{boundary}\r\nContent-Type: application/json; charset=UTF-8\r\n\r\n"
                f"{json.dumps(meta, ensure_ascii=False)}\r\n"
                f"--{boundary}\r\nContent-Type: {ctype}\r\n\r\n").encode() \
               + f.read_bytes() + f"\r\n--{boundary}--".encode()
        req = urllib.request.Request(
            UPLOAD + "?uploadType=multipart", data=body, method="POST",
            headers={"Authorization": f"Bearer {token}",
                     "Content-Type": f"multipart/related; boundary={boundary}"})
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                sent.append(json.loads(r.read().decode()).get("name", f.name))
        except Exception as e:
            failed.append(f"{f.name}: {str(e)[:60]}")
    work.setdefault("activity", []).append(
        {"role": "system", "text": f"Drive 내보내기: {len(sent)}개"
                                   + (f" · 실패 {len(failed)}" if failed else ""),
         "ts": time.strftime("%Y-%m-%dT%H:%M:%S")})
    _save(work)
    return {"ok": True, "sent": sent, "failed": failed}
