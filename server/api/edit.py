from __future__ import annotations

import hashlib
import json
import time
from pathlib import Path

from fastapi import APIRouter, Body, File, HTTPException, UploadFile

from core.revision import dsd_locator, dsd_revision
from server.api.works import _load, _save, _resolve_doc_path, ensure_paired_excel, keep_first_edit_copy

router = APIRouter(prefix="/api/works", tags=["edit"])


def _doc_path(work: dict) -> Path | None:
    return _resolve_doc_path(work)


def _doc_sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()[:12]


def _read_text(path: Path) -> str:
    contents, _ = dsd_revision._extract_contents(path.read_bytes())
    text, _ = dsd_revision._decode_contents(contents)
    return text


@router.post("/{tid}/document")
async def upload_document(tid: str, file: UploadFile = File(...)):
    work = _load(tid)
    data = await file.read()
    if not data:
        raise HTTPException(400, "빈 파일입니다.")
    try:
        dsd_revision._extract_contents(data)
    except Exception as e:
        raise HTTPException(400, f".dsd 로 열 수 없습니다: {e}")
    dest = Path(work["dir"]) / (file.filename or "document.dsd")
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(data)
    work["document"] = str(dest)
    work.setdefault("activity", []).append(
        {"role": "system", "text": f"문서 등록: {dest.name} ({len(data):,} bytes)",
         "ts": time.strftime("%Y-%m-%dT%H:%M:%S")})
    if dest.suffix.lower() == ".dsd":
        ensure_paired_excel(dest, work)
    _save(work)
    return {"ok": True, "document": dest.name, "size": len(data)}


@router.get("/{tid}/cells")
def list_cells(tid: str, limit: int = 300):
    work = _load(tid)
    doc = _doc_path(work)
    if not doc:
        raise HTTPException(400, "등록된 문서가 없습니다 — 먼저 .dsd 를 올리세요.")
    sc = dsd_locator.scan(_read_text(doc))
    cells = [{"cell_id": c["cell_id"], "value": str(c.get("value") or ""),
              "table": c.get("table"), "row": c.get("row"), "col": c.get("col")}
             for c in sc.cells]
    return {"ok": True, "document": doc.name, "count": len(cells),
            "base_sha": _doc_sha(doc), "cells": cells[:limit]}


def _binding_for_cell(work: dict, cell_id: str) -> tuple[str, dict] | tuple[None, None]:
    mp = Path(work.get("dir") or "") / "mapping.json"
    if not mp.exists():
        return None, None
    try:
        mapping = json.loads(mp.read_text(encoding="utf-8"))
    except Exception:
        return None, None
    for mid, rule in (mapping or {}).items():
        b = (rule or {}).get("binding") or {}
        hit = (str((b.get("target_locator") or {}).get("cell_id") or "") == cell_id
               or str((rule or {}).get("cell") or "") == cell_id)
        if hit:
            return mid, b
    return None, None


@router.get("/{tid}/cell-context")
def cell_context(tid: str, cell_id: str):
    work = _load(tid)
    doc = _doc_path(work)
    if not doc:
        raise HTTPException(400, "등록된 문서가 없습니다.")
    mid, b = _binding_for_cell(work, cell_id)
    provenance = {}
    if b:
        from core.backdata import impact
        from server.api.reconcile import _loader
        rows = impact.reconcile(_read_text(doc), {mid: {'binding': b}}, loader=_loader)
        provenance = rows[0] if rows else {}
    return {"ok": True, "base_sha": _doc_sha(doc), "document": doc.name, "provenance": provenance,
            "bound": bool(b),
            "manifest_id": mid or "",
            "dataset": (b or {}).get("dataset", ""),
            "record_key": (b or {}).get("record_key", ""),
            "field": (b or {}).get("field", "")}


@router.post("/{tid}/edit-para")
def edit_paragraph(tid: str, payload: dict = Body(...)):
    work = _load(tid)
    doc = _doc_path(work)
    if not doc:
        raise HTTPException(400, "등록된 문서가 없습니다.")
    if doc.suffix.lower() != ".dsd":
        raise HTTPException(400, "문단 편집은 .dsd 문서만 지원합니다.")
    pid = str((payload or {}).get("para_id") or "").strip().lstrip("p")
    new_text = (payload or {}).get("new_text")
    if not pid.isdigit() or new_text is None:
        raise HTTPException(400, "para_id 와 new_text 는 필수입니다.")
    base_sha = str((payload or {}).get("base_sha") or "").strip()
    cur_sha = _doc_sha(doc)
    if base_sha and base_sha != cur_sha:
        raise HTTPException(409, "다른 변경이 먼저 반영되었습니다 — 새로고침 후 다시 시도하세요.")
    from core.codec import dsd_body_edit as _be
    from core.codec import dsd_codec as _dc
    from core.codec import dsd_splice as _sp
    data = doc.read_bytes()
    info = _dc.extract_dsd_bytes(data)
    text, enc = _dc.decode_contents(info["contents"])
    n_before = len(_be.scan_paragraphs(text))
    try:
        patched = _be.replace_paragraph(
            text, int(pid), str(new_text),
            expect=str((payload or {}).get("base_text") or "") or None)
    except ValueError as e:
        raise HTTPException(409, str(e))
    if len(_be.scan_paragraphs(patched)) != n_before:
        raise HTTPException(400, "편집 결과 문서 구조가 달라져 저장하지 않았습니다.")
    out = _sp.splice_contents(data, patched.encode(enc))
    keep_first_edit_copy(work, doc)
    doc.write_bytes(out)
    ensure_paired_excel(doc, work)
    old_plain = str((payload or {}).get("base_text") or "")
    work.setdefault("activity", []).append(
        {"role": "system",
         "text": (f"문단 편집 p{pid}: '{old_plain[:40]}' → '{str(new_text)[:40]}'"),
         "ts": time.strftime("%Y-%m-%dT%H:%M:%S")})
    _save(work)
    return {"ok": True, "para_id": f"p{pid}", "base_sha": _doc_sha(doc)}


@router.post("/{tid}/edit")
def edit_cell(tid: str, payload: dict = Body(...)):
    work = _load(tid)
    doc = _doc_path(work)
    if not doc:
        raise HTTPException(400, "등록된 문서가 없습니다.")
    cell_id = str((payload or {}).get("cell_id") or "").strip()
    new_value = (payload or {}).get("new_value")
    if not cell_id or new_value is None:
        raise HTTPException(400, "cell_id 와 new_value 는 필수입니다.")
    base_sha = str((payload or {}).get("base_sha") or "").strip()
    cur_sha = _doc_sha(doc)
    if base_sha and base_sha != cur_sha:
        raise HTTPException(409, "다른 변경이 먼저 반영되었습니다 — 새로고침 후 다시 시도하세요.")
    data = doc.read_bytes()
    text = _read_text(doc)
    try:
        loc = dsd_locator.locator_for_cell(text, cell_id=cell_id)
    except Exception as e:
        raise HTTPException(400, f"셀을 찾지 못했습니다: {e}")
    res = dsd_revision.apply_change_set(
        data, [{"locator": loc, "new_value": str(new_value)}], actor="kindart-web")
    if not res.get("ok"):
        err = res.get("error") or {}
        raise HTTPException(400, f"{err.get('code', 'VALIDATION_FAILED')}: {err.get('message', '')}")
    keep_first_edit_copy(work, doc)
    doc.write_bytes(res["bytes"])
    ensure_paired_excel(doc, work)
    d0 = (res.get("diff") or [{}])[0]
    ver = res.get("verification") or {}
    work.setdefault("activity", []).append(
        {"role": "system",
         "text": (f"셀 편집 {cell_id}: '{str(d0.get('old') or '')[:40]}' → "
                  f"'{str(new_value)[:40]}' (검증 well_formed={bool(ver.get('well_formed'))})"),
         "ts": time.strftime("%Y-%m-%dT%H:%M:%S")})
    _save(work)
    bd_note = ""
    if (payload or {}).get("also_backdata"):
        mid, b = _binding_for_cell(work, cell_id)
        if not b:
            bd_note = " (공용데이터 미갱신 — 이 셀은 공용데이터와 연결되어 있지 않습니다)"
        else:
            from core.backdata import impact
            from server.api.reconcile import _bd_dir
            ds = str(b.get("dataset") or "")
            yml_path = _bd_dir() / f"{ds}.yaml"
            if not yml_path.exists():
                bd_note = f" (정본 미갱신 — backdata/{ds}.yaml 없음)"
            else:
                patched, why = impact.patch_backdata_value(
                    yml_path.read_text(encoding="utf-8"),
                    str(b.get("record_key") or ""), str(b.get("field") or ""),
                    str(new_value))
                if patched:
                    yml_path.write_text(patched, encoding="utf-8")
                    bd_note = f" · 공용데이터 {ds} 갱신"
                    work["activity"].append(
                        {"role": "system",
                         "text": f"정본 갱신 {ds}.{b.get('field')} ({b.get('record_key')}) → {new_value}",
                         "ts": time.strftime("%Y-%m-%dT%H:%M:%S")})
                else:
                    bd_note = f" (정본 갱신 실패 — {why})"
        _save(work)
    return {"ok": True, "cell_id": cell_id, "old": d0.get("old"), "new": str(new_value),
            "base_sha": _doc_sha(doc), "backdata_note": bd_note,
            "verification": {"well_formed": bool(ver.get("well_formed")),
                             "images_ok": bool((ver.get("images_ok") or {}).get("ok"))}}
