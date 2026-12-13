from __future__ import annotations

import io
import urllib.parse

from fastapi import APIRouter, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import Response

from core.codec import dsd_codec

router = APIRouter(prefix="/api/convert", tags=["convert"])


def _attachment(name: str) -> dict:
    quoted = urllib.parse.quote(name)
    return {"Content-Disposition": f"attachment; filename*=UTF-8''{quoted}"}


@router.post("/dsd-to-excel")
async def dsd_to_excel(file: UploadFile = File(...)):
    data = await file.read()
    if not data:
        raise HTTPException(400, "빈 파일입니다.")
    try:
        out = dsd_codec.make_form_workbook(data, file.filename or "upload.dsd")
        wb = out[0] if isinstance(out, tuple) else out
    except Exception as e:
        raise HTTPException(400, f"dsd 해석 실패: {e}")
    buf = io.BytesIO()
    wb.save(buf)
    name = (file.filename or "form").rsplit(".", 1)[0] + ".xlsx"
    headers = _attachment(name)
    if isinstance(out, tuple) and out[1].get("note"):
        headers["X-Convert-Messages"] = urllib.parse.quote(out[1]["note"])
    return Response(buf.getvalue(),
                    media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers=headers)


@router.post("/excel-to-dsd")
async def excel_to_dsd(file: UploadFile = File(...)):
    data = await file.read()
    if not data:
        raise HTTPException(400, "빈 파일입니다.")
    try:
        dsd_bytes, summary = dsd_codec.build_bytes(data)
    except Exception as e:
        raise HTTPException(400, f"엑셀→DSD 변환 실패: {e}")
    if not summary.get("xml_ok"):
        raise HTTPException(422, "생성된 XML 구조 이상 — 엑셀 입력을 확인하세요.")
    name = (file.filename or "doc").rsplit(".", 1)[0] + ".dsd"
    headers = _attachment(name)
    msgs = summary.get("messages") or []
    if msgs:
        headers["X-Convert-Messages"] = urllib.parse.quote("; ".join(msgs[:5]))
    return Response(dsd_bytes, media_type="application/octet-stream", headers=headers)


import re as _re


@router.post("/url-to-dsd")
async def url_to_dsd(request: Request, url: str | None = Form(None)):
    raw_url = (url or "").strip()
    if not raw_url:
        try:
            body = await request.json()
            raw_url = str(body.get("url") or "").strip()
        except Exception:
            pass

    m = _re.search(r"rcpNo=(\d{14})", raw_url) or _re.search(r"\b(\d{14})\b", raw_url)
    if not m:
        raise HTTPException(400, "14자리 DART 접수번호(rcpNo)를 찾을 수 없습니다. (예: https://dart.fss.or.kr/dsaf001/main.do?rcpNo=20260729900143 또는 20260729900143)")
    rcpno = m.group(1)

    from core.codec import fixture_builder
    from core.dart.tools import _get_api_key
    import tempfile

    key = _get_api_key()
    if not key:
        raise HTTPException(400, "OpenDART API 키가 설정되지 않았습니다 — 환경설정에서 DART API 키를 등록하세요.")

    try:
        with tempfile.TemporaryDirectory() as tmpdir:
            from starlette.concurrency import run_in_threadpool
            dsd_path = await run_in_threadpool(fixture_builder.build_fixture, rcpno, cache_dir=tmpdir, api_key=key, port=True)
            dsd_bytes = dsd_path.read_bytes()
            name = f"DART_{rcpno}.dsd"
            return Response(dsd_bytes, media_type="application/octet-stream", headers=_attachment(name))
    except Exception as e:
        raise HTTPException(500, f"DSD 생성 실패: {e}")

