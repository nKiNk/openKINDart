from __future__ import annotations

import time
from pathlib import Path

from fastapi import APIRouter, File, HTTPException, UploadFile

from server.api.reconcile import _doc, _loader, _mapping, _text
from server.api.works import _load, _save

from core.backdata import impact

router = APIRouter(prefix="/api/works", tags=["manifest"])

STATUS_KO = {
    "confirmed": "확정",
    "prefilled": "선입력",
    "needs_input": "입력대기",
    "drift": "불일치",
    "locator_fail": "셀 확인 불가",
}

STATUS_TONE = {
    "confirmed": "ok", "prefilled": "info", "needs_input": "soon",
    "drift": "urgent", "locator_fail": "urgent",
}


def _classify(r: dict) -> str:
    st = r.get("status")
    if st == "locator_fail":
        return "locator_fail"
    if not str(r.get("doc_value") or "").strip():
        return "needs_input"
    if st == "drift":
        return "drift"
    return "prefilled"


@router.get("/{tid}/manifest")
def manifest(tid: str):
    work = _load(tid)
    mapping = _mapping(work)
    if not mapping:
        return {"ok": True, "items": [], "summary": _summary([]),
                "note": "연결(mapping.json)이 없습니다 — 셀을 백데이터에 연결하면 여기에 출처가 표시됩니다."}
    try:
        results = impact.reconcile(_text(_doc(work)), mapping, loader=_loader)
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(400, f"매니페스트 조회 실패: {e}")

    items = []
    for r in results:
        st = _classify(r)
        items.append({
            "manifest_id": r.get("manifest_id"),
            "label": r.get("label") or r.get("field") or r.get("manifest_id"),
            "period": r.get("period", ""),
            "cell_id": r.get("cell_id", ""),
            "doc_value": r.get("doc_value", ""),
            "backdata_value": r.get("backdata_value"),
            "dataset": r.get("dataset", ""),
            "record_key": r.get("record_key", ""),
            "field": r.get("field", ""),
            "status": st,
            "status_ko": STATUS_KO.get(st, st),
            "tone": STATUS_TONE.get(st, "calm"),
            "reason": r.get("reason", ""),
        })
    items.sort(key=lambda x: ({"needs_input": 0, "drift": 1, "locator_fail": 2,
                               "prefilled": 3, "confirmed": 4}.get(x["status"], 9),
                              str(x["label"])))
    return {"ok": True, "items": items, "summary": _summary(items)}


def _summary(items: list[dict]) -> dict:
    n = len(items)
    cnt = {k: 0 for k in STATUS_KO}
    for it in items:
        cnt[it["status"]] = cnt.get(it["status"], 0) + 1
    filled = n - cnt.get("needs_input", 0)
    missing = [it["label"] for it in items if it["status"] == "needs_input"][:5]
    return {
        "total": n, "filled": filled,
        "percent": (round(filled * 100 / n) if n else 0),
        "confirmed": cnt.get("confirmed", 0),
        "prefilled": cnt.get("prefilled", 0),
        "needs_input": cnt.get("needs_input", 0),
        "drift": cnt.get("drift", 0),
        "locator_fail": cnt.get("locator_fail", 0),
        "missing_top": missing,
        "missing_more": max(0, cnt.get("needs_input", 0) - len(missing)),
        "chips": [{"label": STATUS_KO[k], "count": cnt.get(k, 0),
                   "tone": STATUS_TONE[k]}
                  for k in ("prefilled", "needs_input", "drift", "locator_fail")
                  if cnt.get(k, 0)],
    }


@router.post("/{tid}/sources")
async def upload_sources(tid: str, files: list[UploadFile] = File(...)):
    work = _load(tid)
    base = Path(work.get("dir") or "")
    if not base.is_dir():
        raise HTTPException(400, "작업 폴더가 없습니다.")
    dst_dir = base / "소스"
    dst_dir.mkdir(parents=True, exist_ok=True)
    saved = []
    for f in files or []:
        rel = str(f.filename or "").replace("\\", "/").strip("/")
        parts = [x for x in rel.split("/") if x not in ("", ".", "..")]
        if not parts:
            continue
        data = await f.read()
        if not data:
            continue
        dest = dst_dir.joinpath(*parts)
        try:
            dest.resolve().relative_to(dst_dir.resolve())
        except ValueError:
            continue
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(data)
        saved.append("/".join(parts))
    if not saved:
        raise HTTPException(400, "저장할 파일이 없습니다.")
    work.setdefault("activity", []).append(
        {"role": "system", "text": "소스 자료 추가: " + ", ".join(saved),
         "ts": time.strftime("%Y-%m-%dT%H:%M:%S")})
    work["updated"] = time.strftime("%Y-%m-%dT%H:%M:%S")
    _save(work)
    return {"ok": True, "saved": saved, "count": len(saved)}


TODO_ORDER = ["locator_fail", "drift", "needs_input"]


def _blank_cells(work: dict) -> list[dict]:
    from core.viewer import renderer
    try:
        res = renderer.render(_text(_doc(work)))
    except Exception:
        return []
    import re as _re
    text = _text(_doc(work))
    order = []
    for m in _re.finditer(r"<(TITLE|TABLE)\b", text):
        order.append((m.group(1), m.start()))
    titles = _re.findall(r"<TITLE[^>]*>(.*?)</TITLE>", text, _re.S)
    heading_for_table: dict = {}
    ti = tbl = 0
    cur = ""
    for kind, _pos in order:
        if kind == "TITLE":
            if ti < len(titles):
                cur = _re.sub(r"<[^>]+>", "", titles[ti]).strip()[:40]
            ti += 1
        else:
            tbl += 1
            heading_for_table[tbl] = cur or "(제목 없음)"

    out = []
    for cid, c in res.cells.items():
        if str(c.get("text") or "").strip():
            continue
        if c.get("tag") not in ("TU", "TD"):
            continue
        t = c.get("table")
        out.append({"cell_id": cid, "label": "",
                    "where": heading_for_table.get(t) or f"표 {t}"})
    return out


def _next_action(work: dict, items: list[dict], counts: dict) -> dict:
    if not work.get("document"):
        return {"text": "문서가 아직 없습니다 — 서식을 고르거나 .dsd 를 올리세요.",
                "action": "document", "tone": "info"}
    if not items:
        blank = counts.get("_blank", 0)
        if blank:
            return {"text": f"아직 비어 있는 칸 {blank:,}개 — 자료를 올리거나 "
                            "에이전트에게 채우도록 요청하세요.",
                    "action": "upload", "tone": "soon"}
        return {"text": "빈 칸이 없습니다 — 제출 전 점검으로 넘어가세요.",
                "action": "verify", "tone": "ok"}
    if counts.get("locator_fail"):
        return {"text": f"셀을 찾지 못한 항목 {counts['locator_fail']}건 — 서식 버전이 "
                        "바뀌었는지 확인하세요.", "action": "fix", "tone": "urgent"}
    if counts.get("drift"):
        return {"text": f"문서와 정본이 다른 항목 {counts['drift']}건 — 어느 쪽에 맞출지 "
                        "정하세요.", "action": "reconcile", "tone": "urgent"}
    if counts.get("needs_input"):
        return {"text": f"아직 비어 있는 칸 {counts['needs_input']}개 — 자료를 올리면 "
                        "대부분 자동으로 채워집니다.", "action": "upload", "tone": "soon"}
    return {"text": "빈 칸과 불일치가 없습니다 — 제출 전 점검으로 넘어가세요.",
            "action": "verify", "tone": "ok"}


@router.get("/{tid}/todo")
def todo(tid: str):
    from server.api.works import _load
    work = _load(tid)
    try:
        data = manifest(tid)
        items = data.get("items") or []
    except Exception:
        items = []
    counts: dict = {}
    for it in items:
        counts[it.get("_status") or it.get("status_key") or ""] = 0
    inv = {v: k for k, v in STATUS_KO.items()}
    counts = {}
    for it in items:
        key = inv.get(it.get("status_ko") or "", "")
        if key:
            counts[key] = counts.get(key, 0) + 1
    if not items:
        blanks = _blank_cells(work)
        counts["_blank"] = len(blanks)
        by_table: dict = {}
        for b in blanks:
            k = b.get("where") or "기타"
            g = by_table.setdefault(k, {"status_ko": STATUS_KO["needs_input"],
                                        "tone": STATUS_TONE["needs_input"],
                                        "where": k, "count": 0, "cells": []})
            g["count"] += 1
            if len(g["cells"]) < 5:
                g["cells"].append({"cell_id": b["cell_id"], "label": ""})
        missing = sorted(by_table.values(), key=lambda g: -g["count"])[:20]
        return {"ok": True, "tid": tid,
                "next": _next_action(work, items, counts),
                "missing": missing,
                "summary": {STATUS_KO["needs_input"]: len(blanks)} if blanks else {}}

    groups: dict = {}
    for it in items:
        key = inv.get(it.get("status_ko") or "", "")
        if key not in TODO_ORDER:
            continue
        where = it.get("section") or it.get("path") or "기타"
        g = groups.setdefault((key, where), {"status_ko": it.get("status_ko"),
                                             "tone": it.get("tone"),
                                             "where": where, "count": 0,
                                             "cells": []})
        g["count"] += 1
        if len(g["cells"]) < 5:
            g["cells"].append({"cell_id": it.get("cell_id"), "label": it.get("label")})
    missing = sorted(groups.values(),
                     key=lambda g: (TODO_ORDER.index(inv.get(g["status_ko"], "needs_input"))
                                    if inv.get(g["status_ko"]) in TODO_ORDER else 9,
                                    -g["count"]))
    return {"ok": True, "tid": tid,
            "next": _next_action(work, items, counts),
            "missing": missing[:20],
            "summary": {STATUS_KO.get(k, k): v for k, v in counts.items()}}


@router.get("/{tid}/checklist")
def checklist(tid: str):
    from server.api.works import _load as _lw, list_works as _ls
    work = _lw(tid)
    try:
        others = [w for w in (_ls().get("works") or []) if w.get("tid") != tid]
    except Exception:
        others = []
    prev = None
    for w in sorted(others, key=lambda x: x.get("created", ""), reverse=True):
        d = Path(w.get("dir") or "")
        if (d / "소스").is_dir() and any((d / "소스").rglob("*")):
            prev = w
            break
    if not prev:
        return {"ok": True, "items": [],
                "note": "지난 작업이 아직 없습니다 — 다음 번 같은 보고서를 만들 때 "
                        "이번에 모은 자료가 준비물 목록이 됩니다."}
    have = {p.name.lower() for p in (Path(work.get("dir") or "") / "소스").rglob("*")
            if p.is_file()}
    items = []
    for p in sorted((Path(prev["dir"]) / "소스").rglob("*")):
        if not p.is_file():
            continue
        items.append({"name": p.name,
                      "arrived": p.name.lower() in have,
                      "from": prev.get("title", "")})
    return {"ok": True, "items": items[:50], "from": prev.get("title", ""),
            "arrived": sum(1 for i in items if i["arrived"]),
            "note": f"지난 작업 '{prev.get('title','')}' 에 모았던 자료 기준입니다."}
