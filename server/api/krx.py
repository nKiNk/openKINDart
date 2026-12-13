from __future__ import annotations

import io
import time
import urllib.parse

from fastapi import APIRouter, Body, File, HTTPException, UploadFile
from fastapi.responses import Response

from core.codec import dsd_codec, ksd_codec, ksd_form
from core.forms import store

router = APIRouter(prefix="/api/krx", tags=["krx"])


def _form_ver(code: str) -> str:
    import re
    for f in (store.forms_dir() / "krx" / str(code)).glob("*.xfm"):
        m = re.search(r"\(([^)]+)\)", f.name)
        if m:
            return m.group(1)
    return ""


def _form_code(contents: str) -> str:
    import re
    for pat in (r'\bcode\s*=\s*"([A-Za-z0-9_\-]+)"',
                r"<[^>]*FormCode[^>]*>([^<]+)<",
                r'\bformCode\s*=\s*"([^"]+)"'):
        m = re.search(pat, contents)
        if m:
            return m.group(1).strip()
    return ""


def _attachment(name: str) -> dict:
    return {"Content-Disposition": f"attachment; filename*=UTF-8''{urllib.parse.quote(name)}"}


@router.post("/ksd-to-excel")
async def ksd_to_excel(file: UploadFile = File(...)):
    data = await file.read()
    if not data:
        raise HTTPException(400, "빈 파일입니다.")
    try:
        contents = ksd_codec.read_contents(data)
        facts = ksd_codec.extract_facts(contents)
        code = _form_code(contents)
        wb = ksd_codec.facts_to_workbook(facts, None, code)
        from core.codec import ksd_form as _kf
        _kf.write_unit_forms_sheet(wb, ksd_codec.extract_unit_forms(contents))
        ws = wb.create_sheet("_원본")
        ws.sheet_state = "hidden"
        dsd_codec.embed_original(ws, data)
    except Exception as e:
        raise HTTPException(400, f".ksd 해석 실패: {e}")
    buf = io.BytesIO()
    wb.save(buf)
    name = (file.filename or "krx").rsplit(".", 1)[0] + ".xlsx"
    return Response(buf.getvalue(),
                    media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers=_attachment(name))


@router.post("/inspect")
async def inspect_ksd(file: UploadFile = File(...)):
    data = await file.read()
    if not data:
        raise HTTPException(400, "빈 파일입니다.")
    try:
        contents = ksd_codec.read_contents(data)
        facts = ksd_codec.extract_facts(contents)
        units = ksd_codec.extract_unit_forms(contents)
    except Exception as e:
        raise HTTPException(400, f".ksd 해석 실패: {e}")
    return {"ok": True, "fact_count": len(facts), "unit_forms": units[:50],
            "facts": facts[:100]}


@router.post("/excel-to-ksd")
async def excel_to_ksd(file: UploadFile = File(...),
                       original: UploadFile | None = File(None)):
    data = await file.read()
    if not data:
        raise HTTPException(400, "빈 파일입니다.")
    try:
        import openpyxl
        wb = openpyxl.load_workbook(io.BytesIO(data), data_only=True)
        wbf = openpyxl.load_workbook(io.BytesIO(data))
    except Exception as e:
        raise HTTPException(400, f"엑셀을 열 수 없습니다: {e}")

    def _meta(key):
        if "_meta" in wb.sheetnames:
            return next((str(r[1]) for r in wb["_meta"].iter_rows(values_only=True)
                         if r and r[0] == key and r[1]), None)
        return None

    code = (_meta("code") or _meta("form_code") or "").strip()

    if "_입력맵" in wb.sheetnames:
        if not code:
            raise HTTPException(400, "엑셀에서 서식코드를 찾지 못했습니다 — "
                                     "'서식 라이브러리'에서 받은 입력 엑셀을 쓰세요.")
        xfm = ksd_form.load_embedded_xfm(wb) or store.load_xfm(code)
        if not xfm:
            raise HTTPException(400, f"거래소 서식 {code} 를 보유하고 있지 않습니다 — "
                                     "'서식 라이브러리'에서 먼저 받으세요.")
        bad = []
        for r in wb["_입력맵"].iter_rows(min_row=2, values_only=True):
            if not (r and r[0] and r[1]):
                continue
            try:
                if wbf["서식"][str(r[1])].data_type == "f" and wb["서식"][str(r[1])].value is None:
                    bad.append(str(r[1]))
            except Exception:
                continue
        if bad:
            raise HTTPException(
                400, f"수식인데 계산값이 없는 셀 {len(bad)}곳: {', '.join(bad[:5])}"
                     f"{' 외' if len(bad) > 5 else ''} — Excel 에서 파일을 한 번 열어 "
                     "저장한 뒤 다시 올리세요.")
        rows = ksd_form.read_form_rows(wb)
        ver = _meta("version") or _form_ver(code)
        try:
            out = ksd_codec.build_new_ksd(
                xfm, rows, isur_cd=(_meta("isur_cd") or ""), code=code,
                ver=ver, doc_date=time.strftime("%Y-%m-%d"))
        except Exception as e:
            raise HTTPException(400, f".ksd 생성 실패: {e}")
    else:
        orig = await original.read() if original is not None else None
        if not orig and "_원본" in wb.sheetnames:
            orig = dsd_codec.load_embedded_original(wb["_원본"])
        if not orig:
            raise HTTPException(400, "원본 .ksd 가 없습니다 — 원본을 함께 올리거나 "
                                     "'서식 라이브러리'의 입력 엑셀을 쓰세요.")
        try:
            out = ksd_codec.build_ksd(orig, ksd_codec.workbook_values(wb))
        except Exception as e:
            raise HTTPException(400, f".ksd 생성 실패: {e}")

    name = (file.filename or "krx").rsplit(".", 1)[0] + ".ksd"
    return Response(out, media_type="application/octet-stream",
                    headers=_attachment(name))


@router.get("/{code}/form-excel")
def form_excel(code: str):
    xfm = store.load_xfm(code)
    if not xfm:
        raise HTTPException(400, f"거래소 서식 {code} 를 보유하고 있지 않습니다 — "
                                 "'서식 라이브러리'에서 먼저 받으세요.")
    memo = ""
    d = store.forms_dir() / "krx" / code
    for t in sorted(d.glob("*.txt")):
        memo = t.read_text(encoding="utf-8", errors="replace")
        break
    try:
        wb = ksd_form.build_form_workbook(xfm, memo, code=code, name="")
    except Exception as e:
        raise HTTPException(400, f"엑셀 서식 생성 실패: {e}")
    buf = io.BytesIO(); wb.save(buf)
    return Response(buf.getvalue(),
                    media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers=_attachment(f"{code}_입력.xlsx"))


@router.post("/new-ksd")
def new_ksd(payload: dict = Body(...)):
    code = str((payload or {}).get("code") or "").strip()
    if not code:
        raise HTTPException(400, "서식코드(code)가 필요합니다.")
    xfm = store.load_xfm(code)
    if not xfm:
        raise HTTPException(
            400, f"거래소 서식 {code} 를 보유하고 있지 않습니다 — "
                 "'서식 라이브러리 > 거래소 서식'에서 먼저 받으세요.")
    rows = [(str(r.get("localname") or r.get("element") or r.get("label") or ""),
             str(r.get("value") or ""))
            for r in ((payload or {}).get("rows") or [])]
    ver = str((payload or {}).get("version") or "").strip()
    if not ver:
        import re as _re
        for f in (store.forms_dir() / "krx" / code).glob("*.xfm"):
            m = _re.search(r"\(([^)]+)\)", f.name)
            if m:
                ver = m.group(1)
                break
    doc_date = str((payload or {}).get("doc_date") or "").strip() \
        or time.strftime("%Y%m%d")
    try:
        out = ksd_codec.build_new_ksd(
            xfm, rows, isur_cd=str((payload or {}).get("isur_cd") or ""),
            code=code, ver=ver, doc_date=doc_date)
    except Exception as e:
        raise HTTPException(400, f".ksd 생성 실패: {e}")
    unmatched = getattr(ksd_codec.build_new_ksd, "unmatched", []) or []
    supplied = getattr(ksd_codec.build_new_ksd, "supplied", 0) or 0
    if supplied and len(unmatched) >= len({r[0] for r in rows if r[1]}):
        raise HTTPException(
            400, f"넣은 값 {supplied}개가 어느 서식 항목에도 붙지 않았습니다 — "
                 f"'요소(참고)' 열의 요소명으로 보내야 합니다. 받은 이름: "
                 f"{', '.join(unmatched[:5])}")
    headers = _attachment(f"{code}.ksd")
    if unmatched:
        headers["X-Kindart-Unmatched"] = str(len(unmatched))
    return Response(out, media_type="application/octet-stream", headers=headers)
