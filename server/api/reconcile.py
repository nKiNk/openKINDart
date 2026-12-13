from __future__ import annotations

import hashlib
import json
import time
from pathlib import Path

from fastapi import APIRouter, Body, HTTPException

from core import execution
from core.backdata import impact
from core.revision import dsd_locator, dsd_revision
from server.api.works import _load, _save, _resolve_doc_path
from core.config import Settings

router = APIRouter(prefix="/api/works", tags=["reconcile"])


def _doc(work: dict) -> Path:
    p = _resolve_doc_path(work)
    if not p:
        raise HTTPException(400, "등록된 문서가 없습니다 — 먼저 .dsd 를 올리세요.")
    return p


def _mapping(work: dict) -> dict:
    p = Path(work["dir"]) / "mapping.json"
    if not p.exists():
        return {}
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception as e:
        raise HTTPException(400, f"mapping.json 파싱 실패: {e}")


def _bd_dir() -> Path:
    return Path(Settings.load().workspace or ".") / "backdata"


def _loader(dataset: str):
    p = _bd_dir() / f"{dataset}.yaml"
    return p.read_text(encoding="utf-8") if p.exists() else None


def _text(doc: Path) -> str:
    contents, _ = dsd_revision._extract_contents(doc.read_bytes())
    text, _ = dsd_revision._decode_contents(contents)
    return text


@router.get("/{tid}/backdata-links")
def backdata_links(tid: str):
    work = _load(tid)
    doc = _resolve_doc_path(work)
    paired = doc.with_suffix('.xlsx') if doc else None
    if not paired or not paired.is_file():
        return {'sheets': [], 'rows': [], 'file': '', 'total': 0}
    import openpyxl
    from core.codec.dsd_codec import BACKDATA_SHEET, BACKDATA_COLS
    from core.backdata.attach_source import SHEET_PREFIX
    wb = openpyxl.load_workbook(paired, read_only=True, data_only=False)
    try:
        rows, total = [], 0
        if BACKDATA_SHEET in wb:
            sheet = wb[BACKDATA_SHEET]
            total = max(0, sheet.max_row - 1)
            for row in sheet.iter_rows(min_row=2, max_row=min(sheet.max_row, 301), max_col=len(BACKDATA_COLS), values_only=True):
                rows.append({k: str(v) if v is not None else '' for k, v in zip(BACKDATA_COLS, row)})
        return {'file': paired.name, 'sheets': [n for n in wb.sheetnames if n.startswith(SHEET_PREFIX)],
                'rows': rows, 'total': total}
    finally:
        wb.close()


def _review_token(row, binding):
    return hashlib.sha256(json.dumps([row, binding], ensure_ascii=False, sort_keys=True, default=str).encode()).hexdigest()


@router.get("/{tid}/reconcile")
def reconcile(tid: str):
    work = _load(tid)
    mapping = _mapping(work)
    if not mapping:
        return {"ok": True, "results": [], "drift_count": 0,
                "note": "연결(mapping.json)이 없어 대사할 항목이 없습니다."}
    results = impact.reconcile(_text(_doc(work)), mapping, loader=_loader)
    for row in results:
        row["review_token"] = _review_token(row, mapping.get(row["manifest_id"]))
    return {"ok": True, "results": results,
            "match_count": sum(1 for r in results if r["status"] == "match"),
            "drift_count": sum(1 for r in results if r["status"] == "drift"),
            "fail_count": sum(1 for r in results if r["status"] == "locator_fail")}


@router.post("/{tid}/reconcile-apply")
@execution.serialized
def reconcile_apply(tid: str, payload: dict = Body(...)):
    items = [i for i in ((payload or {}).get("items") or []) if isinstance(i, dict)]
    if not items:
        raise HTTPException(400, "items 가 비었습니다.")
    work = _load(tid)
    doc = _doc(work)
    mapping = _mapping(work)
    text = _text(doc)
    data = doc.read_bytes()
    fresh = {x['manifest_id']: x for x in impact.reconcile(text, mapping, loader=_loader)}
    for item in items:
        now = fresh.get(item.get('manifest_id')) or {}
        if item.get('review_token') != _review_token(now, mapping.get(item.get('manifest_id'))):
            raise HTTPException(409, '검토 후 값이 변경되었습니다. 다시 대사하고 선택하세요.')
    changes, bd_patch, errors = [], {}, []
    n_doc = n_bd = 0
    for it in items:
        mid = str(it.get("manifest_id") or "")
        direction = (it.get("direction") or "").strip()
        current = fresh.get(mid) or {}
        if current.get('status') != 'drift' or current.get('apply_error'):
            errors.append(f"{mid}: " + (current.get('apply_error') or '반영할 불일치가 없습니다.'))
            continue
        b = (mapping.get(mid) or {}).get("binding")
        if not isinstance(b, dict):
            errors.append(f"{mid}: 연결 없음")
            continue
        ds, rk, fd = str(b.get("dataset") or ""), str(b.get("record_key") or ""), str(b.get("field") or "")
        try:
            loc = dsd_locator.locator_for_cell(text, cell_id=b["target_locator"]["cell_id"]) \
                if "cell_id" in b.get("target_locator", {}) else dict(b["target_locator"])
            cur = dsd_locator.resolve(text, loc).get("current_value") or ""
        except Exception as e:
            errors.append(f"{mid}: 셀 확인 불가({e})")
            continue
        yml = bd_patch.get(ds) or _loader(ds)
        if yml is None:
            errors.append(f"{mid}: backdata/{ds}.yaml 없음")
            continue
        rec = (((impact._yaml_load(yml) or {}).get("records") or {}).get(rk) or {}).get(fd)
        bv = rec.get("value") if isinstance(rec, dict) else None
        if direction == "doc":
            changes.append({"locator": loc, "new_value": current["to_doc"]})
            n_doc += 1
        elif direction == "backdata":
            nv = current["to_backdata"]
            patched, why = impact.patch_backdata_value(yml, rk, fd, nv)
            if patched is None:
                errors.append(f"{mid}: 정본 패치 실패({why})")
                continue
            bd_patch[ds] = patched
            n_bd += 1
        else:
            errors.append(f"{mid}: direction 은 doc|backdata")
    if not changes and not bd_patch:
        raise HTTPException(400, "적용할 항목이 없습니다" + (f" — {errors[0]}" if errors else ""))
    import uuid
    backup = Path(work['dir']) / '.history' / ('reconcile-' + uuid.uuid4().hex)
    backup.mkdir(parents=True)
    (backup / doc.name).write_bytes(data)
    for ds in bd_patch:
        source = _bd_dir() / f'{ds}.yaml'
        (backup / source.name).write_bytes(source.read_bytes())
    if changes:
        res = dsd_revision.apply_change_set(data, changes, actor="reconcile-apply")
        if not res.get("ok"):
            raise HTTPException(400, f"문서 수정 실패: {(res.get('error') or {}).get('message')}")
        from core import fsatomic
        fsatomic.write_bytes(doc, res["bytes"])
    for ds, txt in bd_patch.items():
        from core import fsatomic
        fsatomic.write_bytes(_bd_dir() / f"{ds}.yaml", txt.encode("utf-8"))
    work.setdefault("activity", []).append(
        {"role": "system",
         "text": f"불일치 정리: 문서 수정 {n_doc}건 · 정본 갱신 {n_bd}건"
                 + (f" · 실패 {len(errors)}건" if errors else ""),
         "ts": time.strftime("%Y-%m-%dT%H:%M:%S")})
    _save(work)
    return {"ok": True, "doc_applied": n_doc, "backdata_applied": n_bd, "errors": errors}
