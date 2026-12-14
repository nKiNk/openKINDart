from __future__ import annotations

import mimetypes
import os
import json
import time
import urllib.parse
import uuid
from pathlib import Path

from fastapi import APIRouter, Body, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, Response

from server.adapters.agent import AgentJob
from server.adapters.agent.api_runner import DirectApiRunner
from server.adapters.agent.engines import ENGINE_PARSERS, ENGINES
from server.adapters.agent.local import LocalSubprocessRunner
from server.adapters.agent.null import NullRunner
from server.adapters.storage.local import LocalStore
from core.config import home
from core import execution

router = APIRouter(prefix="/api/works", tags=["works"])


def _store(root: Path | None = None) -> LocalStore:
    return LocalStore((root or home()) / "data")


STEPS_MAX = 300


def set_draft(tid: str, text: str, root: Path | None = None) -> None:
    try:
        w = _load(tid, root)
        w["draft"] = str(text or "")[:20000]
        w["draft_at"] = time.strftime("%Y-%m-%dT%H:%M:%S")
        _save(w, root)
    except Exception:
        pass


def set_progress(tid: str, text: str, root: Path | None = None) -> None:
    execution.record(text, root=root)
    try:
        w = _load(tid, root)
        w["progress"] = text
        w["progress_at"] = time.strftime("%Y-%m-%dT%H:%M:%S")
        st = list(w.get("steps") or [])
        st.append({"ts": w["progress_at"], "text": text})
        w["steps"] = st[-STEPS_MAX:]
        _save(w, root)
    except Exception:
        pass


def _ar_default_role() -> str:
    from core.agent_policy import DEFAULT_ROLE
    return DEFAULT_ROLE


def with_engine(settings, engine: str = "", model: str = ""):
    import copy
    eng = str(engine or "").strip()
    mdl = str(model or "").strip()
    if not eng and not mdl:
        return settings
    s2 = copy.copy(settings)
    if eng:
        s2.engine = eng
        if not mdl:
            s2.model = ""
    if mdl:
        s2.model = mdl
    return s2


def _runner(settings, tid: str | None = None, role: str = "", root: Path | None = None):
    if settings.runner == "local":
        from server.adapters.agent.api_runner import is_openai_style
        from server.adapters.agent.engines import CLI_ONLY, DEFAULT_MODELS
        if settings.engine not in ENGINES and settings.engine not in DEFAULT_MODELS:
            raise HTTPException(400, f"알 수 없는 엔진: {settings.engine}")
        from core import settings_store as _ss
        secrets = _ss.load_secrets()
        key = secrets.get(f"{settings.engine}_api_key")
        if settings.engine in CLI_ONLY:
            key = ""
        from server.adapters.agent.api_runner import needs_key as _needs_key
        if settings.engine not in CLI_ONLY and (key or not _needs_key(settings.engine)):
            return DirectApiRunner(engine=settings.engine, api_key=key,
                                   log_dir=home() / "logs",
                                   env=_ss.agent_env(settings.engine),
                                   model=settings.model,
                                   on_progress=((lambda t: set_progress(tid, t, root))
                                                if tid else None),
                                   tid=tid or '',
                                   role=role or _ar_default_role())
        from server.adapters.agent.engines import cli_cmd, cli_diag, resolve_cli
        cmd = cli_cmd(settings.engine, settings.model, getattr(settings, "effort", ""))
        exe = resolve_cli(cmd[0])
        if not exe:
            seen = cli_diag(cmd[0])
            if settings.engine in CLI_ONLY:
                raise HTTPException(
                    400, f"{cmd[0]} 이(가) 설치돼 있지 않습니다. 환경설정 → AI 에이전트에서 "
                         f"[설치]를 누르고 로그인한 뒤 다시 시도하세요."
                         + (f" ({seen} — 실행할 수 있는 파일이 아닙니다)" if seen else ""))
            raise HTTPException(
                400, f"{settings.engine} API 키가 없고 {cmd[0]} CLI 도 설치돼 있지 않습니다. "
                     f"환경설정에서 API 키를 등록하세요.")
        cmd = [exe] + cmd[1:]
        return LocalSubprocessRunner(engine_cmd=cmd, log_dir=home() / "logs",
                                     env=_ss.agent_env(settings.engine),
                                     result_parser=ENGINE_PARSERS.get(settings.engine),
                                     engine=settings.engine, model=settings.model,
                                     on_progress=((lambda t: set_progress(tid, t, root))
                                                  if tid else None))
    return NullRunner(queue_dir=home() / "queue")


from core.agent_policy import WORK_RULES, DOCUMENT_POLICY, role_line


def work_policy() -> str:
    return DOCUMENT_POLICY + "\n" + WORK_RULES


def _build_payload(work: dict, instructions: str, role: str = "") -> str:
    doc = _resolve_doc_path(work)
    lines = [f"[작업] {work.get('title', '')} (tid={work['tid']}, 폴더 {work.get('dir','')})"]
    if doc:
        lines.append(f"[문서] {doc.name} (작업용 — 이번에 다루는 공시 문서)")
        xl = doc.with_suffix(".xlsx")
        if xl.is_file():
            lines.append(f"[엑셀 서식] {xl.name}")
    try:
        src_dir = Path(work.get("dir") or "") / "소스"
        srcs = sorted(f.name for f in src_dir.iterdir() if f.is_file()) if src_dir.is_dir() else []
        if srcs:
            lines.append("[소스 자료] " + " · ".join(srcs[:12]))
    except Exception:
        pass
    from core.work_brief import read_brief
    brief = read_brief(Path(work['dir']))
    if brief:
        lines.append('[작업 개요] ' + json.dumps(brief, ensure_ascii=False))
    from core.agent_canon import canon_note
    note = canon_note()
    if note:
        lines.append("")
        lines.append(note)
    from server.work_collaboration import context as collaboration_context
    linked = collaboration_context(work)
    if linked:
        lines.append(linked)
    from core import planning
    lines.append(planning.brief(instructions, role, document=True))
    head = "\n".join(lines)
    role_text = role_line(role)
    return head + "\n\n" + (role_text + "\n\n" if role_text else "") + instructions


import json as _json


def _form_bytes(code: str, kind: str) -> tuple[tuple[str, bytes], str]:
    from server.api import forms as _forms
    if (kind or "dart").lower() == "krx":
        from server.api import krx as _krx
        resp = _krx.new_ksd({"code": code})
        return (f"{code}.ksd", bytes(resp.body)), (store_krx_name(code) or code)
    blob, _ver = _forms._dart_dsd_bytes(code)
    from core.forms import store as _fs
    return (f"{code}.dsd", blob), (_fs.dart_doc_name(code) or code)


def seed_form_doc(work: dict, code: str, kind: str) -> str:
    seed, form_name = _form_bytes(code, kind)
    ws = Path(work["dir"])
    dest = ws / seed[0]
    dest.write_bytes(seed[1])
    work["document"] = str(dest)
    work["form_code"] = code
    work.setdefault("activity", []).append({
        "role": "system",
        "text": f"서식 {code}({form_name}) 등록 — 빈 문서 {seed[0]}",
        "ts": time.strftime("%Y-%m-%dT%H:%M:%S")})
    xl = ensure_paired_excel(dest, work)
    if xl:
        work["activity"].append({
            "role": "system", "text": f"엑셀 서식({xl.name})을 만들었습니다.",
            "ts": time.strftime("%Y-%m-%dT%H:%M:%S")})
    _save(work)
    return seed[0]


def find_work_by_dir(path) -> dict | None:
    want = Path(path).resolve()
    root = home() / "data" / "works"
    if not root.is_dir():
        return None
    for f in sorted(root.glob("*.json")):
        try:
            w = _json.loads(f.read_text(encoding="utf-8"))
        except Exception:
            continue
        d = w.get("dir")
        if d and Path(d).resolve() == want:
            return w
    return None


@execution.serialized
def select_work_document(workspace, path, tid) -> dict:
    w = _load(tid) if tid else find_work_by_dir(workspace)
    if not w or Path(w.get("dir") or "").resolve() != Path(workspace).resolve():
        raise ValueError("이 폴더에 연결된 작업을 찾지 못했습니다.")
    w = _load(w['tid'])
    base = Path(workspace).resolve()
    p = (base / path).resolve()
    if p.parent != base or not p.is_file() or p.suffix.lower() != ".dsd":
        raise ValueError("작업 폴더 바로 아래에 저장한 DSD를 선택하세요. 참고 자료는 선택할 수 없습니다.")
    from core.codec import dsd_direct
    dsd_direct.inspect(p.read_bytes(), what="fields")
    old = w.get("document")
    w["document"] = str(p)
    if old != str(p):
        w.setdefault("activity", []).append({"role": "system", "ts": time.strftime("%Y-%m-%dT%H:%M:%S"),
            "text": f"작업 문서 선택: {p.name} · 이전 문서는 보존했습니다."})
    _save(w)
    return {"ok": True, "document": p.name, "previous_document": Path(old).name if old else None}


def _load(tid: str, root: Path | None = None) -> dict:
    from core import metadata
    try:
        return metadata.load(tid, root)
    except FileNotFoundError:
        raise HTTPException(404, "작업을 찾을 수 없습니다.")


def _editor_open_note(work: dict) -> str:
    try:
        doc = _resolve_doc_path(work)
        if not doc or doc.suffix.lower() != ".dsd" or not doc.is_file():
            return ""
        from core.codec import dsd_meta
        probs = dsd_meta.check_openable(doc.read_bytes())
    except Exception:
        return ""
    if not probs:
        return ""
    return ("DART 편집기에서 열리지 않을 수 있습니다(" + doc.name + "): " + " / ".join(probs[:3])
            + ". 에이전트에게 '편집기 열기 문제를 고쳐 줘'라고 요청하세요.")


def _resolve_doc_path(work: dict) -> Path | None:
    p = work.get("document")
    wdir = work.get("dir")
    wdir_path = Path(wdir).resolve() if wdir else None
    if p:
        path = Path(p)
        if path.is_file():
            return path
        if wdir_path and wdir_path.is_dir():
            p1 = wdir_path / path.name
            if p1.is_file():
                return p1
            p2 = wdir_path / path
            if p2.is_file():
                return p2
    if wdir_path and wdir_path.is_dir():
        dsds = sorted(wdir_path.glob("*.dsd")) + sorted(wdir_path.glob("*.ksd"))
        if dsds:
            return dsds[0]
    return None


def _unit_pkg_dir(pattern: str):
    from core.forms import store as _fs
    code = pattern.split("#", 1)[0].strip()
    if not code.isdigit():
        return None
    d = _fs.dart_dst_path(code)
    return d.parent if d else None


def _unit_candidates(pattern: str) -> list[dict]:
    from core.codec import dsd_units
    d = _unit_pkg_dir(pattern)
    if not d:
        return []
    out = []
    for f in sorted(list(d.glob("*.dsl")) + list(d.glob("*.dslx"))):
        if not dsd_units.match_pattern(pattern, f.name):
            continue
        raw = f.name.split("#", 1)[1] if "#" in f.name else f.name
        raw = _re_units.sub("", raw)
        out.append({"file": f.name,
                    "name": _re_units_num.sub("", raw).strip() or raw,
                    "fillable": f.suffix.lower() == ".dsl"})
    return out


import re as _re_mod
_re_units = _re_mod.compile(r"\.dslx?$")
_re_units_num = _re_mod.compile(r"^[0-9_]+")


def _ksd_main_xfm(doc: Path):
    from core.forms import store as _fs
    code = doc.stem.split("_")[0]
    d = _fs.forms_dir() / "krx" / code
    if not d.is_dir():
        return None, code, ""
    for f in sorted(d.glob("*.xfm")):
        import re as _r
        mv = _r.search(r"\(([^)]+)\)", f.name)
        return f, code, (mv.group(1) if mv else "")
    return None, code, ""


def _ksd_units(work: dict, doc: Path) -> dict:
    from core.codec import ksd_form
    from core.forms import store as _fs
    xfm, code, _ver = _ksd_main_xfm(doc)
    if not xfm:
        return {"ok": True, "points": [], "reason": f"서식 {code} 을 받아 두지 않음"}
    units = ksd_form.extract_insertable_units(xfm.read_text(encoding="utf-8", errors="replace"))
    lib = _fs.forms_dir() / "krx" / "lib"
    done = work.get("units_inserted") or []
    pts = []
    from core.codec import ksd_codec as _kc
    for i, u in enumerate(units):
        f = lib / f"{u['key']}.xfm"
        ok = False
        if f.is_file():
            try:
                ok = bool(_kc.build_unit_block(
                    f.read_text(encoding="utf-8", errors="replace"), []))
            except Exception:
                ok = False
        pts.append({"idx": i, "comment": u.get("name") or u["key"], "pattern": u["key"],
                    "section": "", "aid": "", "note": "",
                    "candidates": ([{"file": f.name, "name": u.get("name") or u["key"],
                                     "fillable": True}] if ok else []),
                    "inserted": [d for d in done if d.get("idx") == i]})
    return {"ok": True, "points": pts, "doc": doc.name, "kind": "ksd"}


def _ksd_insert(work: dict, doc: Path, items: list[dict]) -> list[dict]:
    from core.codec import ksd_codec, ksd_form
    from core.forms import store as _fs
    xfm, code, ver = _ksd_main_xfm(doc)
    if not xfm:
        raise HTTPException(404, f"서식 {code} 을 받아 두지 않음 (환경설정에서 거래소 서식을 받으세요)")
    lib = _fs.forms_dir() / "krx" / "lib"
    units_all = ksd_form.extract_insertable_units(xfm.read_text(encoding="utf-8", errors="replace"))
    done = work.setdefault("units_inserted", [])
    want = {(d["idx"], d["file"]) for d in done}
    put = []
    for it in items:
        idx = int(it.get("idx", -1))
        if not (0 <= idx < len(units_all)):
            raise HTTPException(400, f"단위서식 {idx} 없음")
        u = units_all[idx]
        f = lib / f"{u['key']}.xfm"
        if not f.is_file():
            raise HTTPException(404, f"단위서식 템플릿 없음: {u['key']} (거래소 서식 스크립트로 받으세요)")
        if (idx, f.name) in want:
            continue
        want.add((idx, f.name))
        put.append({"idx": idx, "file": f.name, "name": u.get("name") or u["key"],
                    "ts": time.strftime("%Y-%m-%dT%H:%M:%S")})
    if not put:
        return []
    contents = ksd_codec.read_contents(doc.read_bytes())
    rows = [(fa["localname"], fa["value"]) for fa in ksd_codec.extract_facts(contents)]
    unit_arg = []
    for d in list(done) + put:
        key = str(d["file"]).replace(".xfm", "")
        uf = lib / f"{key}.xfm"
        unit_arg.append({"key": key, "xfm_text": uf.read_text(encoding="utf-8", errors="replace"),
                         "rows": []})
    new = ksd_codec.build_new_ksd(
        xfm.read_text(encoding="utf-8", errors="replace"), rows, isur_cd="", code=code,
        ver=ver, doc_date=time.strftime("%Y%m%d"), units=unit_arg)
    new_c = ksd_codec.read_contents(new)
    missing = [d["name"] for d in put
               if f"Form_{str(d['file']).replace('.xfm', '')}" not in new_c]
    if missing:
        raise HTTPException(422, "삽입할 수 없는 단위서식: " + ", ".join(missing)
                            + " (서식 구조가 달라 이 판에서 못 넣습니다)")
    doc.write_bytes(new)
    done.extend(put)
    return put


@router.get("/{tid}/units")
def work_units(tid: str):
    from core.codec import dsd_units
    work = _load(tid)
    doc = _resolve_doc_path(work)
    if not doc or doc.suffix.lower() not in (".dsd", ".ksd"):
        return {"ok": True, "points": [], "reason": "문서가 없는 작업"}
    if doc.suffix.lower() == ".ksd":
        return _ksd_units(work, doc)
    pts = dsd_units.list_insertions(doc.read_bytes())
    for pt in pts:
        pt["candidates"] = _unit_candidates(pt["pattern"]) if pt["kind"] == "slot" else []
        pt["note"] = (pt.get("note") or "")[:400]
    return {"ok": True, "points": pts, "doc": doc.name, "kind": "dsd"}


@router.post("/{tid}/units/insert")
def work_units_insert(tid: str, payload: dict = Body(...)):
    from core.codec import dsd_units
    work = _load(tid)
    doc = _resolve_doc_path(work)
    if not doc or doc.suffix.lower() not in (".dsd", ".ksd"):
        raise HTTPException(400, "문서가 없는 작업입니다.")
    items = payload.get("items") or []
    if not items:
        raise HTTPException(400, "삽입할 항목이 없습니다.")
    if doc.suffix.lower() == ".ksd":
        put = _ksd_insert(work, doc, items)
        if put:
            xlsx = ensure_paired_excel(doc, work)
            work.setdefault("activity", []).append({
                "role": "system", "ts": time.strftime("%Y-%m-%dT%H:%M:%S"),
                "text": "단위서식 삽입: " + ", ".join(d["name"] for d in put)})
            _save(work)
        return {"ok": True, "inserted": put, "total": len(work.get("units_inserted") or [])}
    data = doc.read_bytes()
    put = []
    for it in sorted(items, key=lambda it: -int(it.get("idx", -1))):
        idx = int(it.get("idx", -1))
        fname = Path(str(it.get("file") or "")).name
        if not fname.endswith((".dsl", ".dslx")):
            raise HTTPException(400, f"단위서식 파일이 아닙니다: {fname}")
        pts = dsd_units.list_insertions(data)
        if not (0 <= idx < len(pts)):
            raise HTTPException(400, f"삽입지점 {idx} 없음")
        pkg = _unit_pkg_dir(pts[idx]["pattern"])
        f = (pkg / fname) if pkg else None
        if not f or not f.is_file() or not dsd_units.match_pattern(pts[idx]["pattern"], fname):
            raise HTTPException(404, f"단위서식 파일 없음: {fname} (서식 패키지를 먼저 받으세요)")
        got = dsd_units.insert_unit(data, idx, f.read_text(encoding="utf-8", errors="replace"), fname)
        if got is None:
            continue
        data = got
        nm = fname.split("#", 1)[-1]
        put.append({"idx": idx, "file": fname,
                    "name": _re_units_num.sub("", _re_units.sub("", nm)).strip(),
                    "ts": time.strftime("%Y-%m-%dT%H:%M:%S")})
    if put:
        keep_first_edit_copy(work, doc)
        doc.write_bytes(data)
        xlsx = ensure_paired_excel(doc, work)
        work.setdefault("activity", []).append({
            "role": "system", "ts": time.strftime("%Y-%m-%dT%H:%M:%S"),
            "text": "단위서식 삽입: " + ", ".join(d["name"] for d in put)
                    + (" · 엑셀 서식 재생성" if xlsx else "")})
        _save(work)
    return {"ok": True, "inserted": put}


@router.post("/{tid}/units/remove")
def work_units_remove(tid: str, payload: dict = Body(...)):
    from core.codec import dsd_units
    work = _load(tid)
    doc = _resolve_doc_path(work)
    if not doc or doc.suffix.lower() != ".dsd":
        raise HTTPException(400, "DSD 문서가 없는 작업입니다.")
    data = doc.read_bytes()
    idx, k = int(payload.get("idx", -1)), int(payload.get("k", -1))
    pts = dsd_units.list_insertions(data)
    if not (0 <= idx < len(pts)) or not (0 <= k < len(pts[idx]["inside"])):
        raise HTTPException(400, f"삽입지점 {idx} 에 단위서식 {k} 없음")
    name = pts[idx]["inside"][k]["name"]
    out = dsd_units.remove_unit(data, idx, k)
    keep_first_edit_copy(work, doc)
    doc.write_bytes(out)
    xlsx = ensure_paired_excel(doc, work)
    work.setdefault("activity", []).append({
        "role": "system", "ts": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "text": "단위서식 삭제: " + name + (" · 엑셀 서식 재생성" if xlsx else "")})
    _save(work)
    return {"ok": True, "removed": {"idx": idx, "k": k, "name": name}}


def _save(work: dict, root: Path | None = None) -> None:
    from core import metadata
    metadata.save(work, root)


def _backdata_rows(work: dict) -> list[dict]:
    try:
        from core.backdata import impact
        from server.api.reconcile import _loader, _mapping
        mapping = _mapping(work)
        if not mapping:
            return []
        rows = []
        for mid, rule in mapping.items():
            b = (rule or {}).get("binding") or {}
            if not b:
                continue
            ds, rk, fd = (str(b.get("dataset") or ""), str(b.get("record_key") or ""),
                          str(b.get("field") or ""))
            val, status = "", ""
            yml = _loader(ds) if ds else None
            if yml:
                try:
                    rec = (impact._yaml_load(yml) or {}).get("records", {}).get(rk, {})
                    f = rec.get(fd)
                    if isinstance(f, dict):
                        val, status = str(f.get("value", "")), str(f.get("status", ""))
                    elif f is not None:
                        val = str(f)
                except Exception:
                    pass
            rows.append({"record_key": rk, "field": fd, "값": val, "dataset": ds,
                         "소스문서": "", "소스버전": "", "status": status,
                         "manifest_id": mid})
        return rows
    except Exception:
        return []


def ensure_paired_excel(dsd_path: Path, work: dict | None = None) -> Path | None:
    if not dsd_path or not dsd_path.is_file():
        return None
    if dsd_path.suffix.lower() == ".ksd":
        try:
            from core.codec import ksd_codec
            xfm, _code, _v = _ksd_main_xfm(dsd_path)
            contents = ksd_codec.read_contents(dsd_path.read_bytes())
            wb = ksd_codec.facts_to_workbook(
                ksd_codec.extract_facts(contents),
                xfm.read_text(encoding="utf-8", errors="replace") if xfm else None,
                form_code=dsd_path.stem.split("_")[0])
            from core.codec import ksd_form as _kf
            _kf.write_unit_forms_sheet(wb, ksd_codec.extract_unit_forms(contents))
            xlsx_path = dsd_path.with_suffix(".xlsx")
            wb.save(xlsx_path)
            return xlsx_path
        except Exception as e:
            print(f"엑셀 서식 생성 에러 ({dsd_path.name}): {e}")
            return None
    if dsd_path.suffix.lower() != ".dsd":
        return None
    try:
        from core.codec import dsd_codec
        data = dsd_path.read_bytes()
        out = dsd_codec.make_form_workbook(data, dsd_path.name)
        wb = out[0] if isinstance(out, tuple) else out
        summ = out[1] if isinstance(out, tuple) and len(out) > 1 else {}
        if work:
            rows = _backdata_rows(work)
            if rows:
                dsd_codec.write_backdata_sheet(wb, rows)
                bad = {(str(d.get("record_key")), str(d.get("field")))
                       for d in (work.get("backdata_drift") or [])}
                if bad:
                    from openpyxl.styles import PatternFill as _PF
                    fill = _PF("solid", start_color="FFF2CC")
                    led = wb[dsd_codec.BACKDATA_SHEET]
                    for r in range(2, led.max_row + 1):
                        if (str(led.cell(r, 1).value or ""), str(led.cell(r, 2).value or "")) in bad:
                            led.cell(r, 7, "drift")
                            for c in range(1, 9):
                                led.cell(r, c).fill = fill
            try:
                from core.backdata import link as _link
                from server.api.reconcile import _loader, _mapping
                pl = ((summ or {}).get("unit_mirrors") or {}).get("placements") or []
                if pl:
                    _link.autolink(wb, pl)
                _link.fill_bound_fields(wb, _mapping(work), _loader)
            except Exception:
                pass
        try:
            from core.backdata import attach_source
            src_dir = dsd_path.parent / "소스"
            if src_dir.is_dir():
                for f in sorted(src_dir.iterdir()):
                    if f.suffix.lower() in (".xlsx", ".csv") and f.is_file():
                        try:
                            attach_source.load_source(wb, f.name, f.read_bytes())
                        except ValueError:
                            pass
        except Exception:
            pass
        xlsx_path = dsd_path.with_suffix(".xlsx")
        if xlsx_path.is_file():
            try:
                import openpyxl as _ox
                from core.codec import excel_carry
                old_wb = _ox.load_workbook(xlsx_path)
                carried = excel_carry.carry_over(old_wb, wb)
                if work is not None and (carried["cells"] or carried["sheets"]
                                         or carried["repeat_rows"]):
                    work.setdefault("activity", []).append(
                        {"role": "system",
                         "text": (f"엑셀 서식 재생성 — 작업 영역 {carried['cells']}칸 · "
                                  f"사용자 시트 {carried['sheets']}개 · 미반영 반복행 "
                                  f"{carried['repeat_rows']}행 이월"),
                         "ts": time.strftime("%Y-%m-%dT%H:%M:%S")})
            except Exception as e:
                print(f"엑셀 서식 이월 경고 ({dsd_path.name}): {e}")
        from core import fsatomic as _fsa
        import io as _io
        _buf = _io.BytesIO(); wb.save(_buf)
        _fsa.write_bytes(xlsx_path, _buf.getvalue())
        _fsa.write_text(dsd_path.with_name("." + dsd_path.name + ".excel-base"),
                       __import__("hashlib").sha256(data).hexdigest())
        return xlsx_path
    except Exception as e:
        print(f"엑셀 서식 생성 에러 ({dsd_path.name}): {e}")
        return None


def store_krx_name(code: str) -> str:
    from core.forms import store as _store
    return (_store.krx_index().get(str(code)) or {}).get("name") or ""


@router.post("")
async def create_work(request: Request):
    ct = request.headers.get("content-type", "")
    title = ""
    upload_name, upload_data = "", b""
    source_role = "target"
    form_code, form_kind = "", "dart"
    if "application/json" in ct:
        try:
            payload = await request.json()
        except Exception:
            payload = {}
        title = str((payload or {}).get("title") or "").strip()
        form_code = str((payload or {}).get("code") or "").strip()
        form_kind = str((payload or {}).get("kind") or "dart").strip().lower()
    else:
        async with request.form() as form:
            title = str(form.get("title") or "").strip()
            file_obj = form.get("file")
            source_role = str(form.get("source_role") or "target")
            form_code = str(form.get("code") or "").strip()
            form_kind = str(form.get("kind") or "dart").strip().lower()
            upload_name = getattr(file_obj, "filename", "") or ""
            if upload_name:
                upload_data = await file_obj.read()

    seed_doc: tuple[str, bytes] | None = None
    if form_code:
        seed_doc, form_name = _form_bytes(form_code, form_kind)
        if not title:
            title = f"{form_name} {time.strftime('%Y-%m-%d')}"

    if not title and upload_name:
        title = Path(upload_name).stem.strip()

    if not title:
        raise HTTPException(400, "title 이 필요합니다.")

    settings = request.app.state.settings
    tid = f"wt_{time.strftime('%Y%m%d%H%M%S')}_{uuid.uuid4().hex[:8]}"
    work = {"tid": tid, "title": title,
            "status": "작성중", "created": time.strftime("%Y-%m-%dT%H:%M:%S"),
            "activity": [{"role": "system", "text": f"작업 생성: {title}",
                          "ts": time.strftime("%Y-%m-%dT%H:%M:%S")}]}
    ws = Path(settings.workspace) / "disclosure" / title
    if ws.exists() and find_work_by_dir(ws):
        ws = Path(settings.workspace) / "disclosure" / f"{title} {tid[-8:]}"
    ws.mkdir(parents=True, exist_ok=True)
    work["dir"] = str(ws)

    if seed_doc:
        dest = ws / seed_doc[0]
        dest.write_bytes(seed_doc[1])
        work["document"] = str(dest)
        work["form_code"] = form_code
        work["activity"].append({
            "role": "system",
            "text": f"서식 {form_code} 로 시작 — 빈 문서 {seed_doc[0]} 등록",
            "ts": time.strftime("%Y-%m-%dT%H:%M:%S")})
        xl = ensure_paired_excel(dest, work)
        if xl:
            work["activity"].append({
                "role": "system", "text": f"엑셀 서식({xl.name})을 만들었습니다.",
                "ts": time.strftime("%Y-%m-%dT%H:%M:%S")})

    if upload_name:
        data = upload_data
        if data:
            parent = ws / "소스" if source_role == "reference" else ws
            parent.mkdir(exist_ok=True)
            dest = parent / Path(upload_name).name
            dest.write_bytes(data)
            if source_role != "reference":
                work["document"] = str(dest)
            work["activity"].append({
                "role": "system",
                "text": f"문서 등록: {dest.name} ({len(data):,} bytes)",
                "ts": time.strftime("%Y-%m-%dT%H:%M:%S")
            })
            if source_role != "reference" and dest.suffix.lower() == ".dsd":
                xl_path = ensure_paired_excel(dest, work)
                if xl_path:
                    work["activity"].append({
                        "role": "system",
                        "text": f"DSD ↔ 엑셀 서식 연동 생성: {xl_path.name}",
                        "ts": time.strftime("%Y-%m-%dT%H:%M:%S")
                    })

    _save(work)
    return {"ok": True, "tid": tid, "dir": work["dir"], "document": work.get("document")}


@router.get("")
def list_works(archived: bool = False):
    from core.metadata import documents
    works = documents(home())
    works = [w for w in works if bool(w.get("archived")) == archived]
    works.sort(key=lambda w: w.get("created", ""), reverse=True)
    from server.api.usage import brief_map
    use = brief_map([w.get("tid") for w in works])
    return {"works": [dict({k: w.get(k) for k in
                            ("tid", "title", "status", "created", "updated", "kind", "document", "dir")},
                           usage=use.get(w.get("tid") or ""))
                      for w in works]}


@router.get("/{tid}")
def get_work(tid: str):
    t0 = time.perf_counter()
    w = _load(tid)
    t_load = time.perf_counter() - t0
    from server.api.usage import brief_map
    w["usage"] = brief_map([tid]).get(tid)
    t_usage = time.perf_counter() - t0 - t_load
    from server.agent_auth import for_work
    w["recovery"] = for_work(w)
    from core import slowlog
    slowlog.note(f"작업 조회 {tid}", time.perf_counter() - t0,
                 f"작업 읽기 {t_load:.2f}s · 사용량 {t_usage:.2f}s · 활동 {len(w.get('activity') or [])}건")
    return w


@router.post("/{tid}/reference-document")
@execution.serialized
def use_document_as_reference(tid: str):
    work = _load(tid)
    doc = _resolve_doc_path(work)
    if not doc:
        raise HTTPException(400, '참고 자료로 옮길 문서가 없습니다.')
    base = Path(work['dir'])
    source = base / '소스'
    source.mkdir(exist_ok=True)
    files = [doc]
    if doc.with_suffix('.xlsx').is_file():
        files.append(doc.with_suffix('.xlsx'))
    if any((source / p.name).exists() for p in files):
        raise HTTPException(409, '같은 이름의 참고 자료가 있습니다.')
    for p in files:
        p.rename(source / p.name)
    work.pop('document', None)
    work.pop('form_code', None)
    work.setdefault('activity', []).append({'role': 'system', 'ts': time.strftime('%Y-%m-%dT%H:%M:%S'),
                                           'text': '참고 자료로 등록: ' + doc.name})
    _save(work)
    return {'ok': True}


@router.get("/{tid}/brief")
def work_brief(tid: str):
    from core.work_brief import read_brief
    work = _load(tid)
    base = Path(work['dir'])
    doc = _resolve_doc_path(work)
    form_name = ''
    if doc and doc.suffix.lower() == '.dsd':
        from core.codec import dsd_codec
        from lxml import etree
        try:
            info = dsd_codec.extract_dsd_bytes(doc.read_bytes())
            xml, _ = dsd_codec.decode_contents(info['contents'])
            root = etree.fromstring(xml.encode('utf-8'), etree.XMLParser(recover=True, resolve_entities=False, encoding='utf-8'))
            form_name = root.findtext('.//DOCUMENT-NAME') or ''
        except (ValueError, OSError, etree.XMLSyntaxError):
            pass
    return {'brief': read_brief(base), 'document': doc.name if doc else '', 'document_form': form_name,
            'form_code': work.get('form_code', ''),
            'references': sorted(p.relative_to(base).as_posix() for p in (base / '소스').rglob('*') if p.is_file())}


@router.put("/{tid}/brief")
@execution.serialized
def save_work_brief(tid: str, payload: dict = Body(...)):
    from core.work_brief import write_brief
    work = _load(tid)
    try:
        write_brief(Path(work['dir']), payload)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    return {'ok': True}


@router.get("/{tid}/history")
def work_history(tid: str, before: float = 0, run_id: str = "", before_event: int = 0):
    _load(tid)
    return execution.history(tid, before=before, run_id=run_id, before_event=before_event)


def _fold_excel_edits(work: dict) -> str:
    doc = _resolve_doc_path(work)
    if not doc or doc.suffix.lower() != ".dsd":
        return ""
    xl = doc.with_suffix(".xlsx")
    if not xl.is_file():
        return ""
    if xl.stat().st_mtime <= doc.stat().st_mtime + 1:
        return ""
    from core.codec import dsd_codec
    data = xl.read_bytes()
    dsd_bytes, summary = dsd_codec.build_bytes(data)
    if not summary.get("xml_ok"):
        raise RuntimeError("생성된 XML 구조 이상 — 엑셀 편집 내용을 확인하세요.")
    doc.write_bytes(dsd_bytes)
    ensure_paired_excel(doc, work)
    edits = summary.get("edits") or summary.get("cells") or ""
    return (f"엑셀 서식({xl.name}) 편집을 문서({doc.name})에 반영했습니다."
            + (f" ({edits})" if edits else ""))


def _touched_since(workspace: str, t0: float) -> int:
    try:
        base = Path(workspace)
        n = 0
        for f in base.rglob("*"):
            if not f.is_file():
                continue
            if ".claude" in f.parts or f.name == "_질문.json":
                continue
            if f.stat().st_mtime > t0:
                n += 1
        return n
    except Exception:
        return -1


RUNNING: set = set()


def sweep_orphans() -> int:
    root = home() / "data" / "works"
    n = 0
    if not root.is_dir():
        return 0
    for f in sorted(root.glob("*.json")):
        try:
            w = _json.loads(f.read_text(encoding="utf-8"))
        except Exception:
            continue
        if w.get("status") == "진행중":
            w["status"] = "보류"
            w["progress"] = ""
            w.setdefault("activity", []).append({
                "role": "system", "ts": time.strftime("%Y-%m-%dT%H:%M:%S"),
                "text": "서버가 꺼져 실행이 끊겼습니다 — 같은 지시를 다시 보내면 이어집니다."})
            f.write_text(_json.dumps(w, ensure_ascii=False, indent=1), encoding="utf-8")
            n += 1
    return n


def _note(tid: str, text: str, root: Path | None = None) -> None:
    w = _load(tid, root)
    w.setdefault("activity", []).append({"role": "system", "text": text, "ts": time.strftime("%Y-%m-%dT%H:%M:%S")})
    _save(w, root)


BEFORE_DIR = ".before"
BEFORE_KEEP = 5


def snapshot_before(tid: str, root: Path | None = None) -> Path | None:
    import shutil
    w = _load(tid, root)
    if not w or not w.get("dir"):
        return None
    p = _resolve_doc_path(w)
    if not p or not p.is_file():
        return None
    d = Path(w["dir"]) / BEFORE_DIR
    d.mkdir(parents=True, exist_ok=True)
    dest = d / f"{time.strftime('%Y%m%dT%H%M%S')}_{p.name}"
    shutil.copy2(p, dest)
    for old in sorted(d.iterdir(), key=lambda x: x.name)[:-BEFORE_KEEP]:
        try:
            old.unlink()
        except OSError:
            pass
    w["run_before"] = f"{BEFORE_DIR}/{dest.name}"
    _save(w, root)
    return dest


def diff_bases(work: dict) -> list[dict]:
    if not work or not work.get("dir"):
        return []
    base = Path(work["dir"])
    doc = _resolve_doc_path(work)
    out: list[dict] = []
    def add(p: Path, kind: str):
        try:
            rel = p.relative_to(base).as_posix()
        except ValueError:
            return
        if doc and p.resolve() == doc.resolve():
            return
        st = p.stat()
        out.append({"rel": rel, "kind": kind, "name": p.name, "size": st.st_size,
                    "when": time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(st.st_mtime))})
    bdir = base / BEFORE_DIR
    if bdir.is_dir():
        for p in sorted(bdir.iterdir(), key=lambda x: x.name, reverse=True):
            if p.is_file():
                add(p, "before")
    for folder in (base / "소스", base):
        if folder.is_dir():
            for p in sorted(folder.glob("*.dsd")):
                if not p.name.startswith("."):
                    add(p, "source")
    if doc:
        for p in sorted(doc.parent.glob(f".{doc.stem}.*.bak{doc.suffix}"), key=lambda x: x.name, reverse=True):
            add(p, "snapshot")
    return out


DAY_KEEP = 20


def _day_copies(doc: Path) -> list[Path]:
    return sorted(doc.parent.glob(f".{doc.stem}.*.day.bak{doc.suffix}"), key=lambda x: x.name)


def before_document(work: dict) -> Path | None:
    if not work or not work.get("dir"):
        return None
    base = Path(work["dir"])
    chosen = work.get("diff_base")
    if chosen:
        p = base / chosen
        if p.is_file():
            return p
    rel = work.get("run_before")
    if rel:
        p = base / rel
        if p.is_file():
            return p
    doc = _resolve_doc_path(work)
    if doc:
        days = _day_copies(doc)
        if days:
            return days[-1]
        baks = sorted(doc.parent.glob(f".{doc.stem}.*.bak{doc.suffix}"), key=lambda x: x.name)
        if baks:
            return baks[0]
    for b in diff_bases(work):
        if b["kind"] == "source":
            return base / b["rel"]
    return None


def keep_first_edit_copy(work: dict, doc: Path | None) -> Path | None:
    try:
        if not doc or doc.suffix.lower() != ".dsd" or not doc.is_file():
            return None
        today = time.strftime("%Y%m%d")
        days = _day_copies(doc)
        if any(d.name.startswith(f".{doc.stem}.{today}T") for d in days):
            return None
        sp = doc.with_name(f".{doc.stem}.{today}T{time.strftime('%H%M%S')}.day.bak{doc.suffix}")
        sp.write_bytes(doc.read_bytes())
        for old in days[:max(0, len(days) + 1 - DAY_KEEP)]:
            try:
                old.unlink()
            except OSError:
                pass
        return sp
    except OSError:
        return None


def _bg_fire(settings, tid: str, job: AgentJob, role: str = "",
             root: Path | None = None):
    t0 = time.time()
    _graded_ok = False
    from server.work_collaboration import fingerprint, publish_changes
    try:
        previous_files = fingerprint(_load(tid, root))
    except Exception as exc:
        previous_files = None
        _note(tid, '연결 작업의 변경 비교 준비 실패: ' + str(exc), root)
    try:
        snapshot_before(tid, root)
    except Exception as exc:
        _note(tid, '작업 전 사본을 남기지 못했습니다.', root)
    RUNNING.add(tid)
    try:
        w0 = _load(tid, root)
        if w0:
            w0["run_engine"] = f"{settings.engine}" + (f" · {settings.model}" if settings.model else "")
            w0["run_started"] = time.strftime("%Y-%m-%dT%H:%M:%S")
            w0["run_phase"] = "running"
            _save(w0, root)
        runner = _runner(settings, tid, role, root)
        from server.adapters.agent.local import LocalSubprocessRunner
        current_work = _load(tid, root)
        current_work['run_transport'] = 'cli' if isinstance(runner, LocalSubprocessRunner) else 'api'
        _save(current_work, root)
        from core import artifacts, planning, calculations
        doc = _resolve_doc_path(current_work)
        protected = role in ("검증", "조사") and doc and doc.is_file()
        original = doc.read_bytes() if protected else None
        needs_check = calculations.required(job.question) or (role == "작성" and planning.formats(job.question))
        before_outputs = artifacts.snapshot(job.workspace) if needs_check else None
        from core import reuse
        review = reuse.begin(job.question, context=current_work.get("title", ""))
        from core import knowledge_history as kh
        guide=kh.begin(tid,"work",job.question,settings,checks=reuse.reminders(job.question+" "+current_work.get("title","")[:200]),
                       role=role,before=current_work.get("run_before",""),document=doc.name if doc else "",
                       input_hash=kh.file_hash(doc))
        job.instructions+=guide
        if job.resume_instructions:
            job.resume_instructions+=guide
        if review.catalog:
            job.instructions += review.catalog
            if job.resume_instructions:
                job.resume_instructions += review.catalog
        with calculations.session(tid, job.workspace, job.question, before_outputs or {}) as audit:
            res = runner.fire(job)
        problems = []
        if original is not None and (not doc.is_file() or doc.read_bytes() != original):
            problems.append("읽기 전용 작업 중 원본 변경 감지. 작업 전 사본과 대조하세요.")
        fold_note = ""
        if res.fired and role == "작성" and calculations.required(job.question):
            fold_note = _fold_excel_edits(current_work)
        if res.fired and before_outputs is not None:
            problems.extend(planning.verify(job.question, res.summary or "",
                                            artifacts.changed(job.workspace, before_outputs), job.workspace, audit))
        problems.extend(kh.result(res.summary or res.reason or "",res.fired and not problems,
                      artifacts.changed(job.workspace,before_outputs) if before_outputs is not None else
                      ([{"path":doc.name,"sha256":kh.file_hash(doc)}] if doc else [])))
        if problems:
            res.fired = False
            res.reason = "확인 필요 — " + " · ".join(problems)
            reuse.remember(job.question, context=current_work.get("title", ""), problem=res.reason)
        summary = (res.summary or "에이전트 실행됨") if res.fired else res.reason
        status = "검증중" if res.fired else (
            "준비중" if (not res.fired and settings.runner == "none") else "보류")
        if problems and calculations.required(job.question):
            status = "확인 필요"
        if res.fired and (Path(job.workspace) / "_질문.json").is_file():
            status = "확인 필요"
        elif res.fired and role == "작성" and _touched_since(job.workspace, t0) == 0:
            status = "보류"
            summary = (str(summary)
                       + "\n\n⚠ 이번 실행은 문서·산출물을 바꾸지 않았습니다"
                       "(답변만 하고 종료). 상위 모델로 바꿔 다시 요청하세요.")
        _graded_ok = bool(res.fired)
        if res.fired and status == "검증중":
            from server import skills_hook
            skills_hook.review_async(tid, res.log_path, job.instructions,
                                     res.summary or "", job.workspace)
    except HTTPException as e:
        summary, status = str(e.detail), "보류"
    except Exception as e:
        summary, status = f"에이전트 실행 오류: {type(e).__name__}: {e}", "보류"
    try:
        from core.notify import notify
        notify(f"작업 {status}", (( _load(tid, root) or {}).get("title") or tid)[:80])
    except Exception:
        pass
    try:
        w = _load(tid, root)
        w.setdefault("activity", []).append(
            {"role": "assistant", "text": summary,
             "ts": time.strftime("%Y-%m-%dT%H:%M:%S")})
        measured = execution.review()
        if measured and measured.summary():
            w["activity"].append({"role": "system", "text": measured.summary(),
                                  "ts": time.strftime("%Y-%m-%dT%H:%M:%S")})
        try:
            if calculations.required(job.question):
                note = fold_note if _graded_ok else ""
            else:
                note = "" if role in ("검증", "조사") else _fold_excel_edits(w)
            if note:
                w["activity"].append({"role": "system", "text": note,
                                      "ts": time.strftime("%Y-%m-%dT%H:%M:%S")})
        except Exception as e:
            w["activity"].append({
                "role": "system",
                "text": f"엑셀 서식 편집을 문서에 반영하지 못했습니다: {e}",
                "ts": time.strftime("%Y-%m-%dT%H:%M:%S")})
        note = _editor_open_note(w)
        if note:
            if role == "작성" and _graded_ok:
                status = "확인 필요"
                _graded_ok = False
            w["activity"].append({"role": "system", "text": note, "ts": time.strftime("%Y-%m-%dT%H:%M:%S")})
        w["status"] = status
        w["progress"] = ""
        w["updated"] = time.strftime("%Y-%m-%dT%H:%M:%S")
        _save(w, root)
        if job.collaboration_id:
            from core.work_collaboration import transition
            transition(job.collaboration_id, "running", "running", result=summary)
        if _graded_ok and not job.collaboration_id and previous_files is not None and not execution.cancelled():
            try:
                publish_changes(tid, summary, previous_files)
            except Exception as exc:
                _note(tid, "연결 작업 전달 실패: " + str(exc), root)
        from server import rubric_flow
        try:
            if _graded_ok:
                rubric_flow.grade(tid, job.question, summary, job.workspace, t0,
                                  settings.engine, settings.model, root)
            else:
                rubric_flow.drop(tid, root)
        except Exception as e:
            _note(tid, f"완료 기준 채점을 못 했습니다: {type(e).__name__}: {e}"[:200], root)
        failed = status == "보류" or (status == "확인 필요" and not _graded_ok)
        execution.outcome("failed" if failed else "finished", summary if failed else "", root)
    except Exception:
        pass
    finally:
        RUNNING.discard(tid)
        try:
            wf = _load(tid, root)
            if wf:
                wf["run_phase"] = "done"
                wf["run_finished"] = time.strftime("%Y-%m-%dT%H:%M:%S")
                _save(wf, root)
        except Exception:
            pass


@router.post("/{tid}/rubric-set")
def set_rubric(tid: str, payload: dict = Body(...)):
    from server import rubric_flow
    try:
        return rubric_flow.set_card(tid, int((payload or {}).get("index", -1)),
                                    str((payload or {}).get("action") or ""), str((payload or {}).get("text") or ""))
    except ValueError as e:
        raise HTTPException(409, str(e))


@router.post("/{tid}/grade-close")
def close_grade(tid: str, payload: dict = Body(...)):
    work = _load(tid)
    i = int((payload or {}).get("index", -1))
    acts = work.get("activity", [])
    if 0 <= i < len(acts) and acts[i].get("role") == "grade":
        acts[i]["state"] = "closed"
        _save(work)
    return {"ok": True}


def _take_rubric(work: dict, payload: dict) -> str:
    from core import rubric as rb
    items = rb.normalize(payload.get("rubric")) if payload.get("rubric") else []
    if not items and payload.get("rubric_text"):
        items = rb.from_text(payload.get("rubric_text"))
    for a in work.get("activity", []):
        if a.get("role") == "rubric" and a.get("state") == "draft":
            a["state"] = "skipped"
    work["rubric"] = items or None
    work.pop("rubric_scope", None)
    work["rubric_req"] = f"q{time.time_ns()}" if items else None
    return rb.prompt_block(items) if items else ""


@router.post("/{tid}/fire")
@execution.serialized
def fire_work(request: Request, tid: str, payload: dict = Body(...)):
    instructions = str((payload or {}).get("instructions") or "").strip()
    if not instructions:
        raise HTTPException(400, "instructions 가 필요합니다.")
    role = str((payload or {}).get("role") or "").strip()
    settings = with_engine(request.app.state.settings,
                           (payload or {}).get("engine") or "",
                           (payload or {}).get("model") or "")
    work = _load(tid)
    if work.get("status") == "진행중" or execution.active(tid):
        raise HTTPException(409, "이미 실행 중입니다 — 끝난 뒤에 다시 요청하세요.")
    try:
        q = Path(work.get("dir") or "") / "_질문.json"
        if q.is_file():
            q.unlink()
    except Exception:
        pass
    from server.agent_skills import plant_mcp
    plant_mcp(work.get("dir") or settings.workspace, tid=tid)
    raw_instructions = instructions
    instructions += _take_rubric(work, payload or {})
    from server.work_collaboration import dispatch_id
    built = _build_payload(work, instructions, role)
    job = AgentJob(tid=tid, collaboration_id=dispatch_id(), question=instructions,
                   instructions=built,
                   policy=work_policy(),
                   resume_instructions=built,
                   workspace=work.get("dir") or settings.workspace,
                   context="\n".join(a["text"] for a in work.get("activity", [])[-5:]))
    eng = f"{settings.engine}{(' ' + settings.model) if settings.model else ''}"
    shown = str((payload or {}).get("label") or "").strip() or raw_instructions
    work.setdefault("activity", []).append(
        {"role": "user",
         "text": (f"[{role} · {eng}] " if role else f"[{eng}] ") + shown,
         "ts": time.strftime("%Y-%m-%dT%H:%M:%S")})
    work["agent_choice"] = {"engine": settings.engine, "model": settings.model}
    work["status"] = "진행중"
    work["updated"] = time.strftime("%Y-%m-%dT%H:%M:%S")
    _save(work)

    import threading
    from server.adapters.agent.engines import tier_warning
    tier_note = tier_warning(settings.engine, settings.model, "document")
    if tier_note:
        work.setdefault("activity", []).append(
            {"role": "system", "text": "주의: " + tier_note,
             "ts": time.strftime("%Y-%m-%dT%H:%M:%S")})
        _save(work)
    if not work.get("rubric") and not (payload or {}).get("no_rubric"):
        from server import rubric_flow
        rubric_flow.start_draft(tid, raw_instructions,
                                f"{work.get('title') or ''} · 문서 {Path(str(work.get('document') or '')).name or '없음'}",
                                settings.engine, settings.model, home())
    run_id = execution.start(tid, "work", _bg_fire, args=(settings, tid, job, role, home()),
                    cancel=lambda: cancel_work(tid))
    return {"ok": True, "fired": True, "queued": False, "status": "진행중", "run_id": run_id,
            "warning": tier_note,
            "reason": "에이전트가 백그라운드에서 작업 중입니다."}


@router.get("/{tid}/readiness")
def work_readiness(tid: str):
    from core.codec import dsd_checks
    work = _load(tid)
    if not work:
        raise HTTPException(404, "작업이 없습니다")
    doc = work.get("document") or ""
    if not doc.lower().endswith(".dsd"):
        return {"ok": True, "tid": tid, "supported": False, "reason": ".dsd 문서에서만 점검합니다"}
    p = Path(work["dir"]) / Path(doc).name
    if not p.is_file():
        raise HTTPException(404, "문서 파일이 없습니다")
    r = dsd_checks.readiness(p)
    r.update(ok=True, tid=tid, supported=True)
    return r


def _safe_work_file(work_dir: str, rel_path: str) -> Path:
    if not work_dir:
        raise HTTPException(400, "작업 디렉터리가 설정되지 않았습니다.")
    base = Path(work_dir).resolve()
    p = (base / rel_path).resolve()
    if base != p and base not in p.parents:
        raise HTTPException(400, "워크스페이스 밖 경로 접근 금지")
    if not p.is_file():
        raise HTTPException(404, f"파일을 찾을 수 없습니다: {rel_path}")
    return p


DELIVERABLE_EXT = {".md", ".csv", ".xlsx", ".xls", ".pdf", ".dsd", ".ksd",
                   ".docx", ".hwp", ".hwpx", ".txt", ".json"}
WORKING_EXT = {".py", ".sh", ".bash", ".js", ".log", ".tmp", ".bak", ".pyc",
               ".txt", ".html", ".htm", ".xml"}
WORKING_DIRS = {"__pycache__", ".cache", "tmp", "temp", "원문", "원자료", "raw"}
IMAGE_EXT = {".png", ".jpg", ".jpeg", ".gif", ".webp"}
_MD_REFS: dict = {}


def _md_text(path: str, modified: int) -> str:
    hit = _MD_REFS.get(path)
    if hit and hit[0] == modified:
        return hit[1]
    try:
        text = Path(path).read_text(encoding="utf-8", errors="replace").replace("\\", "/")
    except OSError:
        text = ""
    if len(_MD_REFS) > 400:
        _MD_REFS.clear()
    _MD_REFS[path] = (modified, text)
    return text


def _promote_images(files: list, roots: list) -> None:
    images = [f for f in files if f["ext"] in IMAGE_EXT and f["kind"] == "working"]
    if not images:
        return
    texts = []
    for f in files:
        if f["ext"] == ".md" and f["kind"] in ("deliverable", "prior") and f["size"] <= 2 * 1024 * 1024:
            rel = f["rel_path"]
            base = roots[0]
            if rel.startswith("_귀속/"):
                _, folder, rel = rel.split("/", 2)
                base = next((r for r in roots[1:] if r.name == folder), base)
            texts.append((rel.rsplit("/", 1)[0] + "/" if "/" in rel else "", _md_text(str(base / rel), f["modified"])))
    for f in images:
        rel, name = f["rel_path"], f["name"]
        generic = bool(_re_mod.fullmatch(r"figure-\d+\.\w+", name))
        for folder, text in texts:
            local = rel[len(folder):] if folder and rel.startswith(folder) else rel
            if local in text or (not generic and name in text):
                f["kind"] = "deliverable"
                break


BACKDATA_NAMES = {"mapping.json", "manifest.yaml", "manifest.json"}
BACKDATA_DIRS = {"백데이터", "backdata", "seed", "출처"}

DEP_DIR_SUFFIX = (".dist-info", ".egg-info", ".libs", ".data")
DEP_DIRS = {"site-packages", "__pycache__", "node_modules", ".venv", "venv",
            "bin", "lib", "lib64", "include", "share", ".deps"}
DEP_NAMES = {"top_level.txt", "entry_points.txt", "record", "wheel",
             "installer", "requested", "authors.txt", "license.txt",
             "license.md", "notice", "py.typed", "metadata"}


SYSTEM_NAMES = {"agents.md", "claude.md", "gemini.md", "작업지침.md", "데이터카탈로그.md",
                "disclo_답변.md", "disclo_원본기록.json"}


def _is_system(rel: str) -> bool:
    name = rel.replace("\\", "/").rsplit("/", 1)[-1].lower()
    return name in SYSTEM_NAMES


PRIOR_GRACE_SECONDS = 120


def _created_epoch(work: dict) -> float:
    s = str(work.get("created") or "")[:19]
    try:
        return time.mktime(time.strptime(s, "%Y-%m-%dT%H:%M:%S"))
    except (ValueError, OverflowError):
        return 0.0


def _is_dependency(rel: str) -> bool:
    parts = rel.replace("\\", "/").split("/")
    for d in parts[:-1]:
        if d in DEP_DIRS or d.endswith(DEP_DIR_SUFFIX):
            return True
        if d.startswith("."):
            return True
    return parts[-1].lower() in DEP_NAMES


def _file_kind(rel: str, ext: str) -> str:
    parts = rel.replace("\\", "/").split("/")
    name = parts[-1]
    if parts and parts[0] == "소스":
        return "source"
    if name.startswith(("_", ".")):
        return "working"
    if any(d in WORKING_DIRS for d in parts[:-1]):
        return "working"
    if any(d in BACKDATA_DIRS for d in parts[:-1]):
        return "backdata"
    if name.lower() in BACKDATA_NAMES:
        return "backdata"
    if ext in WORKING_EXT:
        return "working"
    if ext in DELIVERABLE_EXT:
        return "deliverable"
    return "working"


@router.get("/{tid}/question")
def get_question(tid: str):
    work = _load(tid)
    q = Path(work.get("dir") or "") / "_질문.json"
    if not q.is_file():
        return {"ok": True, "exists": False}
    try:
        d = _json.loads(q.read_text(encoding="utf-8"))
    except Exception:
        return {"ok": True, "exists": False}
    opts = [{"값": str(o.get("값") or ""), "설명": str(o.get("설명") or "")}
            for o in (d.get("선택지") or []) if isinstance(o, dict)]
    return {"ok": True, "exists": True,
            "질문": str(d.get("질문") or "").strip()[:500],
            "선택지": opts[:12],
            "자유입력": bool(d.get("자유입력"))}


@router.post("/{tid}/archive")
def archive_work(tid: str, archived: bool = Body(..., embed=True)):
    work = _load(tid)
    if tid in RUNNING or execution.active(tid):
        raise HTTPException(409, "실행 중에는 보관할 수 없습니다. 먼저 중단하세요.")
    work["archived"] = archived
    _save(work)
    return {"ok": True, "tid": tid, "archived": archived}


@router.post("/{tid}/cancel")
def cancel_work(tid: str):
    from server.adapters.agent.api_runner import cancel_ask
    cancel_ask(tid)
    if execution.cancel(tid):
        return {"ok": True, "tid": tid}
    from server.adapters.agent.api_runner import request_cancel
    from server.adapters.agent.local import kill_engine
    kill_engine(tid)
    work = _load(tid)
    request_cancel(tid)
    if tid not in RUNNING:
        work["status"] = "보류"
        work["progress"] = ""
        work.setdefault("activity", []).append({
            "role": "system", "ts": time.strftime("%Y-%m-%dT%H:%M:%S"),
            "text": "실행이 이미 끊겨 있어 바로 멈췄습니다 — 같은 지시를 다시 보내면 이어집니다."})
        _save(work)
        return {"ok": True, "tid": tid, "stopped": True}
    set_progress(tid, "중단 요청됨 — 진행 중인 단계가 끝나면 멈춥니다")
    return {"ok": True, "tid": tid}


def _why_no_excel(doc: Path) -> str:
    try:
        import zipfile
        with zipfile.ZipFile(doc) as z:
            names = z.namelist()
            inner = "contents.xml" if "contents.xml" in names else (names[0] if names else "")
            if not inner:
                return "문서가 비어 있습니다."
            body = z.read(inner)[:1500].decode("utf-8", errors="replace").lstrip().lower()
    except zipfile.BadZipFile:
        return "문서가 온전한 .dsd(zip) 가 아닙니다 — 다시 내려받아 보세요."
    except Exception:
        return "문서를 읽지 못했습니다."
    if body.startswith(("<html", "<!doctype")) or "<head" in body[:400]:
        return ("이 공시는 본문이 HTML 로 작성돼 셀 구조가 없습니다 — 엑셀 서식으로 바꿀 수 "
                "없습니다(고장이 아니라 문서 성질입니다). 내용은 [보기]로 확인하세요.")
    return ("엑셀 서식을 만들지 못했습니다 — 문서 구조를 읽을 수 없습니다. "
            "문서가 온전한지 확인하세요.")


def sync_paired_excel(work: dict) -> None:
    doc = _resolve_doc_path(work)
    if not doc or doc.suffix.lower() != ".dsd":
        return
    xlsx = doc.with_suffix(".xlsx")
    stamp = doc.with_name("." + doc.name + ".excel-base")
    sha = __import__("hashlib").sha256(doc.read_bytes()).hexdigest()
    if xlsx.is_file() and stamp.is_file() and stamp.read_text() == sha:
        return
    if ensure_paired_excel(doc, work) is None:
        raise HTTPException(400, _why_no_excel(doc))


_ANSWER_NAME = _re_mod.compile(r"^답변-(\d{4})(\d{2})(\d{2})-(\d{2})(\d{2})(\d{2})-[0-9a-f]{8}\.md$")
ANSWER_TITLE_MAX = 40


def _answer_titles(work: dict, names) -> dict:
    asks = sorted((str(a.get("ts") or "")[:19], str(a.get("text") or ""))
                  for a in (work.get("activity") or [])
                  if isinstance(a, dict) and a.get("role") == "user" and a.get("ts"))
    if not asks and work.get("question"):
        asks = [(str(work.get("created") or "")[:19], str(work.get("question")))]
    out = {}
    for name in names:
        m = _ANSWER_NAME.match(name)
        if not m:
            continue
        y, mo, d, h, mi, sec = m.groups()
        stamp = f"{y}-{mo}-{d}T{h}:{mi}:{sec}"
        text = next((t for ts, t in reversed(asks) if ts <= stamp), "")
        line = next((" ".join(x.split()) for x in text.splitlines() if x.strip()), "")
        if line:
            out[name] = line if len(line) <= ANSWER_TITLE_MAX else line[:ANSWER_TITLE_MAX - 1].rstrip() + "…"
    return out


MAIN_WORKING_MAX = 200


def _bulk_dir(prefix: str, name: str) -> str:
    if name in DEP_DIRS or name.endswith(DEP_DIR_SUFFIX):
        return "dep"
    return "working" if name in WORKING_DIRS and not prefix.startswith("소스/") else ""


@router.get("/{tid}/files")
def list_work_files(tid: str, scope: str = ""):
    t0 = time.perf_counter()
    work = _load(tid)
    return files_of(work, scope == "main", tid, t0, time.perf_counter() - t0)


def files_of(work: dict, main: bool = False, tid: str = "", t0: float | None = None,
             t_load: float = 0.0):
    t0 = time.perf_counter() if t0 is None else t0
    wdir = work.get("dir", "")
    if not wdir:
        return {"ok": True, "files": []}
    base = Path(wdir).resolve()
    roots = [base] + [Path(x).resolve() for x in (work.get("extra_dirs") or [])]
    roots = [r for r in roots if r.is_dir()]
    if not roots:
        return {"ok": True, "files": []}
    files = []
    skipped = 0
    seen_rel = set()
    since = _created_epoch(work)
    pruned: list = []
    n_working = 0
    for root_i, base_i in enumerate(roots):
      for rel, entry in _scan_files(base_i, skip=_bulk_dir if main else None, skipped=pruned):
            if root_i:
                rel = "_귀속/" + base_i.name + "/" + rel
            if rel in seen_rel:
                continue
            seen_rel.add(rel)
            if _is_dependency(rel) or _is_system(rel):
                skipped += 1
                continue
            ext = os.path.splitext(entry.name)[1].lower()
            kind = _file_kind(rel, ext)
            if main and kind == "working" and ext not in IMAGE_EXT:
                n_working += 1
                if n_working > MAIN_WORKING_MAX:
                    continue
            try:
                st = entry.stat() if kind == "working" else os.stat(entry.path)
            except OSError:
                continue
            if kind == "deliverable" and not root_i and since and st.st_mtime < since - PRIOR_GRACE_SECONDS:
                kind = "prior"
            files.append({
                "name": entry.name,
                "rel_path": rel,
                "size": st.st_size,
                "modified": st.st_mtime_ns,
                "ext": ext,
                "kind": kind,
            })
    _promote_images(files, roots)
    more = main and bool(pruned or n_working > MAIN_WORKING_MAX)
    if more:
        files = [f for f in files if f["kind"] != "working"]
    t_walk = time.perf_counter() - t0 - t_load
    titles = _answer_titles(work, [f["name"] for f in files])
    for f in files:
        if f["name"] in titles:
            f["title"] = titles[f["name"]]
    counts = {k: sum(1 for f in files if f["kind"] == k)
              for k in ("deliverable", "backdata", "source", "working", "prior")}
    from core import slowlog
    slowlog.note(f"파일 목록{' (먼저 받기)' if main else ''} {tid}", time.perf_counter() - t0,
                 f"작업 읽기 {t_load:.2f}s · 폴더 순회 {t_walk:.2f}s · 파일 {len(files)}개 · 숨김 {skipped}개 · 폴더 {len(roots)}곳")
    return {"ok": True, "dir": str(base), "files": files, "counts": counts,
            "skipped_deps": skipped, **({"more": more} if main else {})}


def _scan_files(base, prefix="", skip=None, skipped=None):
    try:
        with os.scandir(base) as it:
            entries = sorted(it, key=lambda e: e.name)
    except OSError:
        return
    dirs = []
    for e in entries:
        if e.name.startswith("."):
            continue
        try:
            if e.is_dir(follow_symlinks=False):
                why = skip(prefix, e.name) if skip else ""
                if why:
                    if why == "working" and skipped is not None:
                        skipped.append(prefix + e.name)
                    continue
                dirs.append(e)
            elif e.is_file():
                yield prefix + e.name, e
        except OSError:
            continue
    for d in dirs:
        yield from _scan_files(d.path, prefix + d.name + "/", skip, skipped)


def _resolve_work_rel(work: dict, file_path: str) -> Path:
    fp = str(file_path or "")
    if fp.startswith("_귀속/"):
        rest = fp[len("_귀속/"):]
        name, _, sub = rest.partition("/")
        for x in (work.get("extra_dirs") or []):
            xp = Path(x)
            if xp.name == name and sub:
                return _safe_work_file(str(xp), sub)
        raise HTTPException(404, "귀속 폴더에 없는 파일입니다")
    return _safe_work_file(work.get("dir", ""), fp)


@router.get("/{tid}/export/{file_path:path}")
def export_work_file(tid: str, file_path: str, format: str = "docx"):
    work = _load(tid)
    p = _resolve_work_rel(work, file_path)
    if p.suffix.lower() not in (".md", ".markdown", ".txt"):
        raise HTTPException(400, "보고서·메모(.md, .txt) 만 변환합니다.")
    text = p.read_text(encoding="utf-8", errors="replace")
    from core import docexport
    title = p.stem
    folder = file_path.replace("\\", "/").rsplit("/", 1)[0] + "/" if "/" in file_path.replace("\\", "/") else ""

    def picture(rel: str):
        rel = str(rel).replace("\\", "/")
        if _re_mod.match(r"^[a-z][a-z0-9+.-]*:|^/|^~", rel, _re_mod.I) or ".." in rel.split("/"):
            return None
        try:
            return _resolve_work_rel(work, folder + rel)
        except HTTPException:
            return None

    def picture_url(rel: str):
        f = picture(rel)
        if not f or f.suffix.lower() not in IMAGE_EXT:
            return None
        return f"/api/works/{urllib.parse.quote(tid)}/files/" + "/".join(
            urllib.parse.quote(x) for x in (folder + str(rel).replace("\\", "/")).split("/") if x and x != ".")

    def picture_bytes(rel: str):
        f = picture(rel)
        try:
            return f.read_bytes() if f and f.suffix.lower() == ".png" and f.stat().st_size <= 20 * 1024 * 1024 else None
        except OSError:
            return None
    if format == "print":
        return HTMLResponse(docexport.to_print_html(text, title, image_url=picture_url))
    if format != "docx":
        raise HTTPException(400, "format 은 docx 또는 print 입니다.")
    data = docexport.to_docx(text, title, image_bytes=picture_bytes)
    name = urllib.parse.quote(title + ".docx")
    return Response(content=data,
                    media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                    headers={"Content-Disposition": f"attachment; filename*=UTF-8''{name}"})


@router.get("/{tid}/files/{file_path:path}")
def get_work_file(tid: str, file_path: str, download: bool = False):
    work = _load(tid)
    p = _resolve_work_rel(work, file_path)
    doc = _resolve_doc_path(work)
    if doc and p.resolve() == doc.with_suffix(".xlsx").resolve():
        sync_paired_excel(work)
    mime, _ = mimetypes.guess_type(str(p))
    disp = "attachment" if download else "inline"
    encoded_name = urllib.parse.quote(p.name)
    headers = {"Content-Disposition": f"{disp}; filename*=UTF-8''{encoded_name}"}
    return FileResponse(p, media_type=mime or "application/octet-stream", headers=headers)


@router.get("/{tid}/sheet/{rel:path}")
def sheet_preview(tid: str, rel: str, limit_rows: int = 300, limit_cols: int = 40):
    work = _load(tid)
    base = Path(work.get("dir") or "").resolve()
    if not base.is_dir():
        raise HTTPException(404, "작업 폴더가 없습니다.")
    target = (base / rel).resolve()
    if base != target and base not in target.parents:
        raise HTTPException(400, "폴더 밖 경로입니다.")
    if not target.is_file():
        raise HTTPException(404, "그런 파일이 없습니다.")
    doc = _resolve_doc_path(work)
    if doc and target == doc.with_suffix(".xlsx").resolve():
        sync_paired_excel(work)
    from server.file_preview import sheet
    return sheet(target, limit_rows, limit_cols)


@router.get("/{tid}/doc/{rel:path}")
def doc_preview(tid: str, rel: str):
    from core import preview as pv
    work = _load(tid)
    base = Path(work.get("dir") or "").resolve()
    if not base.is_dir():
        raise HTTPException(404, "작업 폴더가 없습니다.")
    target = (base / rel).resolve()
    if base != target and base not in target.parents:
        raise HTTPException(400, "폴더 밖 경로입니다.")
    if not target.is_file():
        raise HTTPException(404, "그런 파일이 없습니다.")
    from server.file_preview import document
    return document(target)


@router.get("/{tid}/paired-excel")
def download_paired_excel(tid: str):
    work = _load(tid)
    doc_path = _resolve_doc_path(work)
    if not doc_path or doc_path.suffix.lower() != ".dsd":
        raise HTTPException(400, "등록된 .dsd 문서를 찾을 수 없습니다.")
    xlsx_path = doc_path.with_suffix(".xlsx")
    sync_paired_excel(work)
    if not xlsx_path or not xlsx_path.is_file():
        raise HTTPException(400, _why_no_excel(doc_path))
    encoded_name = urllib.parse.quote(xlsx_path.name)
    headers = {"Content-Disposition": f"attachment; filename*=UTF-8''{encoded_name}"}
    return FileResponse(xlsx_path, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", headers=headers)


@router.post("/{tid}/backdata/register")
def backdata_register(tid: str, payload: dict = Body(...)):
    from core.backdata import register as _rg
    from server.api.reconcile import _bd_dir
    work = _load(tid)
    try:
        got = _rg.register(
            _bd_dir(), Path(work["dir"]) / "mapping.json",
            dataset=str(payload.get("dataset") or ""),
            record_key=str(payload.get("record_key") or ""),
            field=str(payload.get("field") or ""),
            value=payload.get("value"),
            source_doc=str(payload.get("source_doc") or ""),
            source_loc=str(payload.get("source_loc") or "")
                       or (Path(work.get("document") or "").name),
            manifest_id=str(payload.get("manifest_id") or ""),
            cell=str(payload.get("cell") or ""))
    except ValueError as e:
        raise HTTPException(422, str(e))
    doc = _resolve_doc_path(work)
    if doc:
        ensure_paired_excel(doc, work)
    work.setdefault("activity", []).append({
        "role": "system", "ts": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "text": f"공용데이터 등록: {payload.get('dataset')}.{payload.get('record_key')}"
                f".{payload.get('field')} ({got['yaml']})"})
    _save(work)
    return {"ok": True, **got}


def _bound_cells(work: dict) -> set:
    mp = Path(work.get("dir") or "") / "mapping.json"
    if not mp.exists():
        return set()
    try:
        mapping = _json.loads(mp.read_text(encoding="utf-8"))
    except Exception:
        return set()
    out = set()
    for rule in (mapping or {}).values():
        b = (rule or {}).get("binding") or {}
        c = (str((rule or {}).get("cell") or "")
             or str((b.get("target_locator") or {}).get("cell_id") or ""))
        if c:
            out.add(c)
    return out


def _cd_load(name: str) -> tuple:
    import re as _re
    from core.backdata import impact as _imp
    from server.api.reconcile import _bd_dir
    if not _re.fullmatch(r"[A-Za-z0-9_]+", name or ""):
        raise HTTPException(400, "이름이 올바르지 않습니다.")
    p = _bd_dir() / f"{name}.yaml"
    if not p.exists():
        raise HTTPException(404, "그 공용데이터가 없습니다.")
    text = p.read_text(encoding="utf-8")
    return (_imp._yaml_load(text) or {}), text


@router.get("/{tid}/commondata")
def commondata_list(tid: str):
    import re as _re
    from server.api.reconcile import _bd_dir
    _load(tid)
    out = []
    d = _bd_dir()
    if d.is_dir():
        from core.backdata import impact as _imp
        for f in sorted(d.glob("*.yaml")):
            try:
                text = f.read_text(encoding="utf-8")
                data = _imp._yaml_load(text) or {}
            except Exception:
                continue
            recs = data.get("records") or {}
            fields = set()
            origin = ""
            for rec in recs.values():
                for fd, v in (rec or {}).items():
                    fields.add(fd)
                    if not origin and isinstance(v, dict):
                        origin = str(((v.get("source") or {}).get("loc")) or "")
            m = _re.search(r"생성 \((\d{4}-\d{2}-\d{2})\)", text)
            out.append({"name": f.stem, "records": len(recs),
                        "fields": len(fields), "origin": origin,
                        "created": m.group(1) if m else "",
                        "updated": time.strftime("%Y-%m-%d",
                                                 time.localtime(f.stat().st_mtime))})
    return {"ok": True, "datasets": out}


@router.get("/{tid}/commondata/{name}")
def commondata_view(tid: str, name: str):
    _load(tid)
    data, _text = _cd_load(name)
    recs = data.get("records") or {}
    fields: list[str] = []
    for rec in recs.values():
        for fd in (rec or {}):
            if fd not in fields:
                fields.append(fd)
    rows = [{"record_key": rk,
             **{fd: str(((rec or {}).get(fd) or {}).get("value") or "")
                for fd in fields}}
            for rk, rec in recs.items()]
    return {"ok": True, "name": name, "fields": fields, "rows": rows}


@router.post("/{tid}/commondata/{name}/edit")
def commondata_edit(tid: str, name: str, payload: dict = Body(...)):
    from core.backdata import impact as _imp
    from server.api.reconcile import _bd_dir
    work = _load(tid)
    _data, text = _cd_load(name)
    rk = str((payload or {}).get("record_key") or "").strip()
    fd = str((payload or {}).get("field") or "").strip()
    val = str((payload or {}).get("value") or "")
    patched, why = _imp.patch_backdata_value(text, rk, fd, val)
    if patched is None:
        raise HTTPException(422, f"고치지 못했습니다: {why}")
    (_bd_dir() / f"{name}.yaml").write_text(patched, encoding="utf-8")
    work.setdefault("activity", []).append({
        "role": "system", "ts": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "text": f"공용데이터 편집: {name}.{rk}.{fd} → '{val[:30]}'"})
    _save(work)
    return {"ok": True}


@router.post("/{tid}/commondata/{name}/delete-record")
def commondata_delete_record(tid: str, name: str, payload: dict = Body(...)):
    import re as _re
    from server.api.reconcile import _bd_dir
    work = _load(tid)
    _data, text = _cd_load(name)
    rk = str((payload or {}).get("record_key") or "").strip()
    pat = _re.compile(r'^  ["\']?' + _re.escape(rk) + r'["\']?:\s*\n(?:    .*\n?)*',
                      _re.M)
    ntext, n = pat.subn("", text)
    if not n:
        raise HTTPException(404, "그 레코드가 없습니다.")
    (_bd_dir() / f"{name}.yaml").write_text(ntext, encoding="utf-8")
    work.setdefault("activity", []).append({
        "role": "system", "ts": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "text": f"공용데이터 레코드 삭제: {name}.{rk}"})
    _save(work)
    return {"ok": True}


@router.post("/{tid}/commondata/{name}/attach")
def commondata_attach(tid: str, name: str):
    import csv as _csv
    import io as _io
    work = _load(tid)
    got = commondata_view(tid, name)
    buf = _io.StringIO()
    w = _csv.writer(buf)
    w.writerow(["record_key"] + got["fields"])
    for row in got["rows"]:
        w.writerow([row["record_key"]] + [row.get(fd, "") for fd in got["fields"]])
    src = Path(work["dir"]) / "소스"
    src.mkdir(parents=True, exist_ok=True)
    fname = f"공용데이터_{name}.csv"
    (src / fname).write_text("\ufeff" + buf.getvalue(), encoding="utf-8")
    work.setdefault("activity", []).append({
        "role": "system", "ts": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "text": f"공용데이터를 소스로 추가: {fname} ({len(got['rows'])}행 사본)"})
    _save(work)
    return {"ok": True, "file": f"소스/{fname}", "rows": len(got["rows"])}


@router.get("/{tid}/bindings")
def bindings(tid: str):
    return {"ok": True, "cells": sorted(_bound_cells(_load(tid)))}


@router.post("/{tid}/backdata/unregister-batch")
def backdata_unregister_batch(tid: str, payload: dict = Body(...)):
    from core.backdata import register as _rg
    from server.api.reconcile import _bd_dir
    work = _load(tid)
    prefix = str((payload or {}).get("prefix") or "").strip()
    cells = set((payload or {}).get("cells") or [])
    if prefix:
        cells |= {c for c in _bound_cells(work) if c.startswith(prefix)}
    if not cells:
        raise HTTPException(400, "제외할 셀이 없습니다.")
    got = _rg.unregister(_bd_dir(), Path(work["dir"]) / "mapping.json", cells)
    if not got["removed"]:
        raise HTTPException(404, "연결된 셀이 아닙니다.")
    doc = _resolve_doc_path(work)
    if doc:
        ensure_paired_excel(doc, work)
    note = f"공용데이터에서 제외: {got['removed']}건"
    if got["warns"]:
        note += f" · 정본 형식이 달라 연결만 해제 {len(got['warns'])}건"
    work.setdefault("activity", []).append({
        "role": "system", "ts": time.strftime("%Y-%m-%dT%H:%M:%S"), "text": note})
    _save(work)
    return {"ok": True, **got}


@router.post("/{tid}/backdata/register-batch")
def backdata_register_batch(tid: str, payload: dict = Body(...)):
    from core.backdata import register as _rg
    from server.api.reconcile import _bd_dir
    work = _load(tid)
    doc = _resolve_doc_path(work)
    if not doc or doc.suffix.lower() != ".dsd":
        raise HTTPException(400, "표 등록은 .dsd 문서만 지원합니다.")
    items = (payload or {}).get("items") or []
    if not isinstance(items, list) or not items:
        raise HTTPException(400, "items 가 비었습니다.")
    if len(items) > 500:
        raise HTTPException(413, "한 번에 500건까지 등록합니다.")
    label = str((payload or {}).get("label") or "표 등록")[:20]
    superseded = 0
    prefixes = {str((it or {}).get("cell") or "").rsplit("-r", 1)[0].split("-c")[0]
                for it in items if (it or {}).get("cell")}
    prefixes = {p_ + "-" for p_ in prefixes if p_.startswith("t")}
    if prefixes:
        from core.backdata import register as _rg2
        old_cells = {c for c in _bound_cells(work)
                     if any(c.startswith(p_) for p_ in prefixes)}
        if old_cells:
            superseded = _rg2.unregister(
                _bd_dir(), Path(work["dir"]) / "mapping.json", old_cells)["removed"]
    done = skipped = 0
    for it in items:
        rk = str((it or {}).get("record_key") or "").strip()
        fd = str((it or {}).get("field") or "").strip()
        val = str((it or {}).get("value") or "").strip()
        if not (rk and fd and val):
            skipped += 1
            continue
        try:
            _rg.register(_bd_dir(), Path(work["dir"]) / "mapping.json",
                         dataset="doc_items", record_key=rk, field=fd,
                         value=val, source_doc=label,
                         source_loc=Path(work.get("document") or "").name,
                         cell=str((it or {}).get("cell") or ""))
            done += 1
        except ValueError:
            skipped += 1
    if not done:
        raise HTTPException(422, "등록할 값이 없습니다.")
    ensure_paired_excel(doc, work)
    work.setdefault("activity", []).append({
        "role": "system", "ts": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "text": f"{label}: {done}건 등록 (doc_items"
                + (f" · 기존 연결 {superseded}건 대체" if superseded else "")
                + (f" · {skipped}건 제외" if skipped else "") + ")"})
    _save(work)
    return {"ok": True, "count": done, "skipped": skipped}


@router.get("/{tid}/agent-logs")
def agent_logs(tid: str, file: str = ""):
    from core.config import home
    d = home() / "logs"
    _load(tid)
    if file:
        f = d / Path(file).name
        if not f.is_file() or not f.name.startswith(f"{tid}_"):
            raise HTTPException(404, "로그가 없습니다.")
        raw = f.read_text(encoding="utf-8", errors="replace")
        cap = 200_000
        return {"ok": True, "file": f.name, "size": f.stat().st_size,
                "truncated": len(raw) > cap,
                "text": raw[-cap:]}
    rows = []
    if d.is_dir():
        for f in sorted(d.glob(f"{tid}_*.log"), reverse=True):
            st = f.stat()
            rows.append({"file": f.name, "size": st.st_size,
                         "ts": time.strftime("%Y-%m-%d %H:%M:%S",
                                             time.localtime(st.st_mtime))})
    return {"ok": True, "logs": rows}


@router.post("/{tid}/upload-excel")
async def upload_paired_excel(tid: str, file: UploadFile = File(...)):
    work = _load(tid)
    doc_path = _resolve_doc_path(work)
    if not doc_path or doc_path.suffix.lower() != ".dsd":
        raise HTTPException(400, "원복할 대상 .dsd 문서가 등록되어 있지 않습니다.")
    data = await file.read()
    if not data:
        raise HTTPException(400, "빈 파일입니다.")
    from core.codec import dsd_codec
    import hashlib as _hl
    import io as _io0
    import openpyxl as _px0
    cur_sha = _hl.sha256(doc_path.read_bytes()).hexdigest()
    try:
        base_sha = dsd_codec.excel_base_sha(_px0.load_workbook(_io0.BytesIO(data), read_only=False))
    except Exception:
        base_sha = ""
    rebased = None
    if base_sha and base_sha != cur_sha:
        from core.codec import dsd_direct
        try:
            changes, skipped = dsd_codec.rebase_edits(data, doc_path.read_bytes())
        except Exception as e:
            raise HTTPException(400, f"엑셀 서식 변경분 추출 실패: {e}")
        res = dsd_direct.apply(doc_path, changes, expect_sha256=cur_sha) if changes else \
            {"ok": True, "applied": 0, "errors": [], "sha256": cur_sha}
        if not res.get("ok"):
            raise HTTPException(409, "문서가 엑셀을 만든 뒤 바뀌어 변경분을 재적용했으나 충돌: "
                                     + "; ".join(e.get("message", "") for e in res.get("errors") or [])[:300]
                                     + " — 엑셀을 다시 받아 그 칸을 확인하세요.")
        rebased = {"applied": res.get("applied", 0), "skipped": skipped}
        summary = {"mode": "재기반", "applied": res.get("applied", 0), "n_rows": 0,
                   "xml_ok": True, "messages": skipped,
                   "guard": res.get("guard"), "snapshot": res.get("snapshot")}
    else:
        try:
            dsd_bytes, summary = dsd_codec.build_bytes(data)
        except Exception as e:
            raise HTTPException(400, f"엑셀 서식 → DSD 변환 실패: {e}")
        if not summary.get("xml_ok"):
            raise HTTPException(422, "생성된 XML 구조 이상 — 엑셀 입력을 확인하세요.")
        from core import fsatomic as _fsa0
        _fsa0.write_bytes(doc_path, dsd_bytes)
    drift_rows = []
    try:
        import io as _io

        import openpyxl as _px
        from core.backdata import drift as _drift
        from server.api.reconcile import _loader
        wbv = _px.load_workbook(_io.BytesIO(data), data_only=True)
        sheet_rows = dsd_codec.read_backdata_sheet(wbv)
        drift_rows = [d for d in _drift.compare(sheet_rows, _loader)
                      if d["state"] != "match"]
    except Exception:
        drift_rows = []
    work["backdata_drift"] = drift_rows
    ensure_paired_excel(doc_path, work)
    note = f"엑셀 서식({file.filename}) 업로드로 .dsd 원복 반영 완료"
    if rebased is not None:
        note = (f"엑셀 서식({file.filename}) 변경분 {rebased['applied']}건을 현재 문서에 "
                f"재적용(문서가 엑셀 생성 뒤 바뀌어 옛 판을 덮지 않음)")
        if rebased["skipped"]:
            note += " · " + " / ".join(rebased["skipped"])[:200]
    if drift_rows:
        note += f" · 정본과 다른 백데이터 {len(drift_rows)}건"
    work.setdefault("activity", []).append({
        "role": "system", "text": note,
        "ts": time.strftime("%Y-%m-%dT%H:%M:%S")
    })
    _save(work)
    return {"ok": True, "document": doc_path.name, "summary": summary,
            "backdata_drift": drift_rows}


import re as _re


def _empty_ksd_from_title(title: str, base: Path):
    try:
        import re as _re

        from core.codec.dsd_codec import _match_krx_template
        from core.codec.ksd_codec import build_new_ksd
        from core.forms import store as fstore
        xfm, code, name = _match_krx_template(title)
        if not xfm or not code:
            return None, "", ""
        ver = ""
        for f in (fstore.forms_dir() / "krx" / code).glob("*.xfm"):
            mv = _re.search(r"\(([^)]+)\)", f.name)
            if mv:
                ver = mv.group(1)
                break
        out = base / f"{code}.ksd"
        out.write_bytes(build_new_ksd(xfm, [], isur_cd="", code=code, ver=ver,
                                      doc_date=time.strftime("%Y%m%d")))
        return out, code, name
    except Exception:
        return None, "", ""


def _empty_ksd_for(rcpno: str, doc: Path, base: Path):
    try:
        import zipfile

        import re as _re
        with zipfile.ZipFile(doc) as z:
            html = z.read("contents.xml").decode("utf-8", errors="replace")
        m = _re.search(r"<title[^>]*>(.*?)</title>", html, _re.S | _re.I)
        out, _code, _name = _empty_ksd_from_title(
            " ".join((m.group(1) if m else "").split()), base)
        return out
    except Exception:
        return None


_DART_STATUS = {
    "013": "그 접수번호로 DART 에 조회되는 문서가 없습니다.",
    "014": "그 접수번호의 원문이 DART 에 없습니다. 거래소(KIND) 접수번호일 수 있습니다.",
    "020": "DART 키가 하루 한도를 넘겼습니다.",
    "100": "접수번호 형식이 맞지 않습니다.",
    "800": "DART 가 점검 중입니다.",
    "900": "DART 키가 올바르지 않습니다. 환경설정에서 다시 넣으세요.",
}


def _no_original(e: Exception) -> bool:
    m = _re.search(r"<status>(\d+)</status>", str(e))
    return bool(m and m.group(1) in ("013", "014"))


def _import_error(rcpno: str, e: Exception) -> str:
    raw = str(e)
    m = _re.search(r"<status>(\d+)</status>", raw)
    code = m.group(1) if m else ""
    said = _DART_STATUS.get(code)
    if said:
        tail = ""
        if code == "014":
            tail = (" 거래소 공시라면 KIND 주소로 다시 넣으세요: "
                    f"https://kind.krx.co.kr/common/disclsviewer.do?method=search&acptno={rcpno}")
        return f"{said}{tail}"
    return f"가져오지 못했습니다({rcpno}) · {raw[:200]}"


def _from_kind(rcpno: str, base: Path, tid: str, title: str, url: str):
    from core.dart import kind as _kind
    got = _kind.viewer_title(rcpno)
    if not got:
        raise HTTPException(400, f"거래소에서 그 접수번호({rcpno})를 찾지 못했습니다.")
    mm = _re.match(r"\s*\[([^\]]+)\]\s*(.+)$", got)
    company, report = (mm.group(1), mm.group(2)) if mm else ("", got)
    doc, code, form_name = _empty_ksd_from_title(report, base)
    if doc is None:
        raise HTTPException(
            400, f"'{report}' 에 맞는 거래소 서식을 보유하고 있지 않습니다 — "
                 "'공시 자료 > 거래소 서식 파일'에서 먼저 받으세요.")
    work = {
        "tid": tid, "kind": "work", "title": (title or f"{report} ({company})")[:60],
        "document": str(base / doc.name),
        "status": "작성중", "dir": str(base), "doc_kind": "ksd",
        "created": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "activity": [{"role": "system",
                      "text": (f"거래소 공시({rcpno})를 보고 서식 {code} "
                               f"{form_name} 의 빈 골격을 만들었습니다. 값은 채우지 "
                               f"않았습니다 — 원문: {url}"),
                      "ts": time.strftime("%Y-%m-%dT%H:%M:%S")}],
    }
    _save(work)
    return {"ok": True, "tid": tid, "title": work["title"], "document": doc.name,
            "doc_kind": "ksd", "form_code": code, "excel": ""}


@router.post("/import-url")
async def create_work_from_url(request: Request, url: str | None = Form(None), title: str | None = Form(None)):
    raw_url = (url or "").strip()
    work_title = (title or "").strip()
    if not raw_url:
        try:
            body = await request.json()
            raw_url = str(body.get("url") or "").strip()
            work_title = work_title or str(body.get("title") or "").strip()
        except Exception:
            pass

    m = _re.search(r"rcpNo=(\d{14})", raw_url) or _re.search(r"acptno=(\d{14})", raw_url, _re.I) \
        or _re.search(r"\b(\d{14})\b", raw_url)
    if not m:
        raise HTTPException(400, "14자리 접수번호를 찾을 수 없습니다. DART 주소(rcpNo) 또는 "
                                 "거래소 KIND 주소(acptno), 아니면 번호만 넣으세요.")
    rcpno = m.group(1)

    from core.codec import fixture_builder
    from core.dart.tools import _get_api_key

    key = _get_api_key()
    if not key:
        raise HTTPException(400, "OpenDART API 키가 설정되지 않았습니다 — 환경설정에서 DART API 키를 등록하세요.")

    settings = request.app.state.settings
    tid = f"wt_{time.strftime('%Y%m%d%H%M%S')}_{uuid.uuid4().hex[:8]}"
    base = Path(settings.workspace) / "disclosure" / tid
    base.mkdir(parents=True, exist_ok=True)

    from starlette.concurrency import run_in_threadpool
    if _re.search(r"acptno=|kind\.krx", raw_url, _re.I):
        return await run_in_threadpool(_from_kind, rcpno, base, tid, work_title, raw_url)

    try:
        dsd_path = await run_in_threadpool(fixture_builder.build_fixture, rcpno, cache_dir=base, api_key=key, port=True)
        doc_filename = dsd_path.name
        doc_kind = getattr(fixture_builder.build_fixture, "last_kind", "dsd")
        xl_path = None
    except Exception as e:
        if _no_original(e):
            try:
                return _from_kind(rcpno, base, tid, work_title, raw_url)
            except HTTPException:
                pass
        raise HTTPException(500, _import_error(rcpno, e))

    if doc_kind == "html":
        ksd_path = _empty_ksd_for(rcpno, dsd_path, base)
        if ksd_path is not None:
            doc_filename = ksd_path.name
            doc_kind = "ksd"


    work_title = work_title or f"DART 공시 ({rcpno}) 불러오기"
    xl_text = ""
    note = (f"DART 공시 URL({rcpno})에서 .dsd 문서{xl_text}가 자동 생성되어 등록되었습니다."
            if doc_kind != "html" else
            f"DART 공시 URL({rcpno})을 가져왔습니다{xl_text}. 이 공시는 본문이 HTML "
            "(거래소 경유)이라 **편집기로 열거나 셀을 고칠 수는 없습니다** — 엑셀은 "
            "거래소 서식 골격과 추출값으로 만들어집니다.")
    work = {
        "tid": tid, "kind": "work", "title": work_title[:60],
        "document": str(base / doc_filename),
        "status": "작성중", "dir": str(base), "doc_kind": doc_kind,
        "created": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "activity": [{"role": "system", "text": note,
                      "ts": time.strftime("%Y-%m-%dT%H:%M:%S")}]
    }
    if doc_kind == "dsd":
        try:
            from core.forms import version as _fv, form_map as _fm
            vtext = _fm.text_of(base / doc_filename)
            cmp = _fv.compare(vtext, _fm.doc_code_of(vtext))
            if cmp:
                work["form_version"] = cmp
                if not cmp["same"]:
                    work["activity"].append({"role": "system", "text": _fv.notice(cmp),
                                             "ts": time.strftime("%Y-%m-%dT%H:%M:%S")})
        except Exception:
            pass
    _save(work)
    xl_path = ensure_paired_excel(dsd_path, work)
    if doc_kind == "ksd" and dsd_path.is_file():
        try:
            import zipfile
            with zipfile.ZipFile(dsd_path) as z:
                (base / f"{rcpno}_원문.html").write_bytes(z.read("contents.xml"))
            dsd_path.unlink()
        except Exception:
            pass
    if xl_path:
        work["activity"].append(
            {"role": "system", "text": f"엑셀 서식({xl_path.name})을 만들었습니다.",
             "ts": time.strftime("%Y-%m-%dT%H:%M:%S")})
        _save(work)
    return {"ok": True, "tid": tid, "title": work["title"], "document": doc_filename,
            "doc_kind": doc_kind, "excel": xl_path.name if xl_path else ""}
