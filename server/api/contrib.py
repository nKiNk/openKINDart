from __future__ import annotations

import ast
import base64
import gzip
import json
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from pathlib import Path

from fastapi import APIRouter, Body, HTTPException

from core.contrib import incoming as _inc
from core.contrib import scan
from core.skills import store as sk
from core.skills import attach, package
from core.config import home

router = APIRouter(prefix="/api/contrib", tags=["contrib"])

DEFAULT_URL = ("https://script.google.com/macros/s/"
               "AKfycbwZDsIO9W98JXdh7HmVHURRZx9Q501lhXtPLSObJRALMG9fY2KbmDDalK2g6QiZT6k4/exec")
TIMEOUT = 55


def _state_path() -> Path:
    return home() / "contrib.json"


def _state() -> dict:
    p = _state_path()
    if not p.is_file():
        return {}
    try:
        return json.loads(p.read_text(encoding="utf-8")) or {}
    except Exception:
        return {}


def _save_state(d: dict) -> None:
    p = _state_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")


def _install_id() -> str:
    d = _state()
    if not d.get("install"):
        d["install"] = uuid.uuid4().hex[:16]
        _save_state(d)
    return d["install"]


def _server() -> str:
    from core import settings_store as ss
    return str((ss.load_config() or {}).get("contrib_url") or DEFAULT_URL).rstrip("/")


def referral_code() -> str:
    import hashlib
    digest = hashlib.sha256(("kindart-ref:" + _install_id()).encode("utf-8")).digest()
    return base64.b32encode(digest).decode("ascii").lower().rstrip("=")[:8]


@router.get("/share")
def share_link():
    code = referral_code()
    return {"ok": True, "code": code,
            "url": _server() + "?" + urllib.parse.urlencode({"fn": "get", "ref": code})}


def _call(fn: str, body: dict | None = None, **params) -> dict:
    params.setdefault("install", _install_id())
    url = _server() + "?" + urllib.parse.urlencode({"fn": fn, **params})
    data = json.dumps(body or {}).encode("utf-8") if body is not None else None
    tries = 2 if data is None else 1
    raw = None
    for attempt in range(tries):
        req = urllib.request.Request(
            url, data=data, method="POST" if data is not None else "GET",
            headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
                raw = r.read().decode("utf-8", "replace")
            break
        except TimeoutError:
            if attempt + 1 < tries:
                continue
            raise HTTPException(502, "기여 서버가 답이 늦습니다(시간 초과) — 잠시 뒤 다시 시도하세요.")
        except urllib.error.URLError as e:
            if isinstance(getattr(e, "reason", None), TimeoutError) and attempt + 1 < tries:
                continue
            raise HTTPException(502, f"기여 서버에 연결하지 못했습니다: {getattr(e, 'reason', e)}")
        except Exception as e:
            raise HTTPException(502, f"기여 서버 호출 실패: {type(e).__name__}")
    try:
        return json.loads(raw)
    except Exception:
        raise HTTPException(502, "기여 서버가 JSON 을 주지 않았습니다(서버 승인 여부를 확인하세요)")


def _body_of(name: str) -> str:
    s = sk.get(name)
    if not s:
        raise HTTPException(404, "스킬을 찾을 수 없습니다.")
    return str(s.get("body") or "")


@router.get("/state")
def state():
    d = _state()
    shared = d.get("shared") or {}
    if any((v or {}).get("status") == "대기" for v in shared.values()):
        try:
            now = {str(x.get("id")): str(x.get("status") or "")
                   for x in (_call("mine").get("items") or [])}
        except HTTPException:
            now = {}
        changed = False
        for name in list(shared):
            v = shared[name] or {}
            got = now.get(str(v.get("id")))
            if v.get("status") != "대기" or not got or got == "대기":
                continue
            if got == "올림":
                v["status"] = got
            else:
                shared.pop(name)
            changed = True
        if changed:
            _save_state(d)
    return {"ok": True, "install": _install_id(),
            "shared": d.get("shared") or {}, "server": _server()}


@router.get("/scan")
def scan_one(name: str):
    r = scan.inspect(_body_of(name))
    cands = []
    sk_meta = sk.get(name)
    if sk_meta:
        from pathlib import Path as _P

        from core.skills import attach
        from core.config import Settings as _S
        try:
            cands = attach.candidates(sk_meta, _P(_S.load().workspace))
        except (ValueError, OSError) as exc:
            raise HTTPException(422, str(exc)) from exc
    available = {c['name']: attach._texty(Path(c['path'])) for c in cands}
    selected = {c['name'] for c in cands if c['pick']}
    pending = list(selected)
    while pending:
        rel = pending.pop()
        if not rel.endswith('.py'):
            continue
        try:
            required, _ = package.dependencies(rel, available[rel], available)
        except SyntaxError:
            continue
        for dep in required - selected:
            selected.add(dep)
            pending.append(dep)
    for c in cands:
        c['pick'] = c['name'] in selected
    return {"ok": True, "name": name, "auto": r["auto"], "warn": r["warn"],
            "preview": r["masked"] if r["warn"] else r["redacted"],
            "files": [{k: c[k] for k in ("name", "size", "pick")} for c in cands]}


def _prepare_upload(p):
    from core.config import Settings
    name = str(p.get('name') or '').strip()
    mode = str(p.get('mode') or 'mask')
    if mode not in {'mask', 'raw'}:
        raise HTTPException(400, '공유 방식을 확인하세요.')
    skill = sk.get(name)
    if not skill:
        raise HTTPException(404, '스킬을 찾을 수 없습니다.')
    r = scan.inspect(str(skill.get('body') or ''))
    body = r['masked'] if mode == 'mask' else r['redacted']
    cands = attach.candidates(skill, Path(Settings.load().workspace))
    available = {c['name']: attach._texty(Path(c['path'])) for c in cands}
    try:
        files, _ = attach.read_picked(cands, [str(x) for x in (p.get('files') or [])])
        errors = []
        for f in files:
            original = f['text']
            fr = scan.inspect(original)
            f['text'] = fr['masked'] if mode == 'mask' else fr['redacted']
            if f['name'].endswith('.py'):
                try:
                    if ast.dump(ast.parse(original)) != ast.dump(ast.parse(f['text'])):
                        errors.append(f["name"] + ': 가림 처리로 실행 코드가 변경됩니다. 키·경로·회사값을 입력 설정으로 분리하세요.')
                except SyntaxError:
                    errors.append(f['name'] + ': Python 문법을 확인하세요.')
        report = package.audit(body, files, available, str(skill.get('script') or ''))
        report['errors'] = errors + report['errors']
        report['ok'] = not report['errors']
        return skill, r, body, files, report
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.post('/check')
def check_upload(payload: dict = Body(...)):
    _, _, _, _, report = _prepare_upload(payload or {})
    return report


@router.post("/upload")
def upload(payload: dict = Body(...)):
    p = payload or {}
    s, r, body, files, report = _prepare_upload(p)
    if not report['ok']:
        raise HTTPException(422, ' · '.join(report['errors']))
    input_notes = str(p.get('input_notes') or '').strip()
    if report['inputs']:
        if not input_notes:
            raise HTTPException(422, '입력 파일의 자동 생성 여부 또는 준비 방법을 작성하세요: ' + ' · '.join(report['inputs']))
        if len(input_notes) > 2000:
            raise HTTPException(422, '입력 파일 안내는 2,000자 이내로 작성하세요.')
        clean = scan.inspect(input_notes)
        body += '\n\n## 입력 파일 준비\n' + (clean['masked'] if p.get('mode', 'mask') == 'mask' else clean['redacted'])
    name = s['name']
    mode = p.get('mode', 'mask')
    note = ''
    extra = automation_bundle(s, mode)
    if extra:
        have = {f["name"] for f in files}
        files = files + [f for f in extra if f["name"] not in have]
        note = f"자동 작업 설정을 같이 올렸습니다(인자 {extra[-1]['_params']}개)." if extra[-1].get("_params") is not None else ""
        files = [{"name": f["name"], "text": f["text"]} for f in files]

    envelope = json.dumps({"body": body, "files": files}, ensure_ascii=False)
    out = _call("contrib", {
        "install": _install_id(), "kind": "skill", "name": name,
        "when_to_use": str(s.get("when_to_use") or ""), "payload": envelope})
    if not out.get("ok"):
        raise HTTPException(400, str(out.get("error") or "올리지 못했습니다"))

    d = _state()
    d.setdefault("shared", {})[name] = {
        "id": out.get("id"), "ts": time.strftime("%Y-%m-%d %H:%M"),
        "mode": mode, "warn": len(r["warn"]), "status": str(out.get("status") or "")}
    _save_state(d)
    return {"ok": True, "name": name, "id": out.get("id"), "mode": mode,
            "status": str(out.get("status") or ""),
            "files": [f["name"] for f in files], "note": note}


def automation_settings(skill: dict) -> dict | None:
    from core.automations import store as au
    want = {au.slug(skill.get("name") or "")}
    meta = next((m for m in au.list_all()
                 if au.slug(m.get("source") or "") in want or au.slug(m.get("name") or "") in want), None)
    if not meta or not meta.get("pipeline"):
        return None
    params = []
    for p in meta.get("params") or []:
        q = {k: v for k, v in p.items() if k not in ("evidence",)}
        if q.get("secret"):
            q["default"] = ""
        params.append(q)
    defaults = {k: v for k, v in (meta.get("defaults") or {}).items()
                if not any(p.get("key") == k and p.get("secret") for p in params)}
    return {"kindart_settings": 1, "name": meta.get("name"), "summary": meta.get("summary", ""),
            "params": params, "defaults": defaults, "pipeline": list(meta.get("pipeline") or []),
            "contract": meta.get("contract") or {}, "expected": meta.get("expected") or [],
            "output_rules": meta.get("output_rules") or [], "output_mode": meta.get("output_mode", "files"),
            "timeout": meta.get("timeout"), "schedule": meta.get("schedule", "")}


def automation_bundle(skill: dict, mode: str = "mask") -> list[dict]:
    from core.automations import store as au
    settings = automation_settings(skill)
    if not settings:
        return []
    out = []
    for stage in settings["pipeline"]:
        code = au.stage_code(settings["name"], stage)
        if not code:
            continue
        fr = scan.inspect(code)
        text = fr["masked"] if mode == "mask" else fr["redacted"]
        try:
            if ast.dump(ast.parse(code)) != ast.dump(ast.parse(text)):
                text = code
        except SyntaxError:
            continue
        out.append({"name": stage, "text": text})
    for p in settings["params"]:
        for k in ("label", "help", "empty_label", "note"):
            if isinstance(p.get(k), str) and p[k]:
                p[k] = scan.inspect(p[k])["masked"]
    out.append({"name": attach.SETTINGS_FILE, "text": json.dumps(settings, ensure_ascii=False, indent=1),
                "_params": len(settings["params"])})
    return out


@router.post("/down")
def down(payload: dict = Body(...)):
    name = str((payload or {}).get("name") or "").strip()
    d = _state()
    hit = (d.get("shared") or {}).get(name)
    if not hit:
        raise HTTPException(404, "올린 기록이 없습니다.")
    try:
        _call("withdraw", {"install": _install_id(), "id": hit.get("id")})
    except HTTPException:
        pass
    d["shared"].pop(name, None)
    _save_state(d)
    return {"ok": True, "name": name}


@router.get("/catalog")
def catalog():
    _push_usage()
    out = _call("manifest", install=_install_id())
    if not out.get("ok"):
        raise HTTPException(502, str(out.get("error") or "목록을 받지 못했습니다"))
    local = sk.list_skills()
    taken = _state().get("references") or {}
    items = []
    for x in (out.get("items") or []):
        nm = str(x.get("name") or "")
        if x.get("kind") == "reference":
            got = taken.get(str(x.get("skill_id") or ""))
            try:
                ver = int((got or {}).get("version") or 0)
            except (TypeError, ValueError):
                ver = 0
            items.append({**x, "mine": bool(got), "installed_names": [], "hidden_names": [], "installed_version": ver})
            continue
        installed = [s for s in local if (x.get("skill_id") and s.get("from_catalog") == x["skill_id"])
                     or s.get("name") == nm]
        versions = [int(s.get("version") or 1) for s in installed
                    if s.get("from_catalog") == x.get("skill_id")]
        items.append({**x, "mine": bool(installed),
                      "installed_names": [s["name"] for s in installed],
                      "hidden_names": [s["name"] for s in installed if s.get("no_candidate")],
                      "installed_version": max(versions, default=0)})
    return {"ok": True, "items": items}


@router.get("/peek")
def peek(skill_id: str):
    got = _call("peek", skill_id=skill_id)
    if not got.get("ok"):
        raise HTTPException(400, str(got.get("error") or "찾을 수 없습니다"))
    return got


@router.post("/adopt")
def adopt(payload: dict = Body(...)):
    sid = str((payload or {}).get("skill_id") or "").strip()
    if not sid:
        raise HTTPException(400, "skill_id 가 필요합니다.")
    got = _call("fetch", skill_id=sid)
    if not got.get("ok"):
        raise HTTPException(400, str(got.get("error") or "받지 못했습니다"))

    body = str(got.get("body") or "")
    files = [f for f in (got.get("files") or []) if isinstance(f, dict)]
    whole = "\n".join([body, str(got.get("when_to_use") or "")]
                      + [str(f.get("text") or "") for f in files])
    risk = _inc.inspect(whole)
    if not risk["ok"]:
        raise HTTPException(400, "받지 않았습니다 · " + _inc.summary(risk))

    name = str(got.get("name") or sid)
    if sk.get(name):
        base, n = name, 2
        while sk.get(f"{base} ({n})"):
            n += 1
        name = f"{base} ({n})"
    saved = []
    if files:
        from core.skills import attach
        try:
            saved = attach.save_refs(home(), name, files)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc

    sk.save({"name": name,
             "when_to_use": str(got.get("when_to_use") or ""),
             "body": body,
             "from_catalog": sid,
             "risk": _inc.summary(risk),
             "refs": [Path(x).relative_to(attach.ref_dir(home(), name)).as_posix() for x in saved],
             "version": int(got.get("version") or 1)})
    return {"ok": True, "name": name, "skill_id": sid,
            "warn": risk["warn"], "risk": _inc.summary(risk),
            "files": [Path(x).name for x in saved]}


REF_KINDS = {
    "taxonomy": "거래소 서식 분류표",
    "forms": "거래소 서식 정의",
}


def _unpack(blob: str) -> list[dict]:
    got = json.loads(gzip.decompress(base64.b64decode(blob)).decode("utf-8"))
    return got if isinstance(got, list) else []


def _local_stamp(v) -> str:
    from datetime import datetime, timezone
    s = str(v or "").strip()
    if not s:
        return ""
    try:
        if s.endswith("Z"):
            dt = datetime.fromisoformat(s[:-1].split(".")[0]).replace(tzinfo=timezone.utc).astimezone()
        else:
            dt = datetime.fromisoformat(s.split(".")[0])
        return dt.strftime("%Y-%m-%dT%H:%M:%S")
    except ValueError:
        return ""


def newest_set(hits: list[dict]) -> list[dict]:
    import re as _re
    groups: dict[str, list[dict]] = {}
    for h in hits:
        m = _re.search(r"\((\d+)/(\d+)\)\s*$", str(h.get("name") or ""))
        groups.setdefault(m.group(2) if m else "", []).append(h)
    if len(groups) <= 1:
        return hits
    return max(groups.values(), key=lambda g: max(_local_stamp(x.get("updated")) for x in g))


def form_is_newer(server: dict, local: dict, pack_is_new: bool) -> bool:
    from core.forms import store as fstore
    sv, lv = fstore.version_key(server.get("ver")), fstore.version_key(local.get("version"))
    if sv and lv:
        if sv != lv:
            return sv > lv
        return bool(server.get("fetched")) and str(server.get("fetched")) > str(local.get("fetched") or "")
    if lv:
        return False
    return pack_is_new


@router.post("/reference/take")
def reference_take(payload: dict = Body(...)):
    sid = str((payload or {}).get("skill_id") or "").strip()
    if not sid:
        raise HTTPException(400, "skill_id 가 필요합니다.")
    got = _call("fetch", skill_id=sid)
    if not got.get("ok"):
        raise HTTPException(400, str(got.get("error") or "받지 못했습니다"))
    from core.forms import store as fstore
    files = got.get("files") or []
    if got.get("gz"):
        files = _unpack(str(got["gz"]))
    d = _state()
    seen = (d.get("references") or {}).get(sid)
    pack_is_new = seen is None or str(seen.get("version")) != str(got.get("version"))
    added = skipped = updated = 0
    pack_at = _local_stamp((payload or {}).get("updated"))
    tax_day, tax_took = pack_at[:10], False
    for f in files:
        nm = Path(str(f.get("name") or "")).name
        txt = str(f.get("text") or "")
        if not nm or not txt:
            continue
        if nm == "krx_taxonomy_meta.json":
            try:
                tax_day = str(json.loads(txt).get("excel_date") or "") or tax_day
            except Exception:
                pass
            continue
        if nm == "krx_taxonomy.json":
            p = home() / "catalog" / "krx_taxonomy.json"
            had = p.is_file()
            if had and p.read_text(encoding="utf-8", errors="replace") == txt:
                tax_took = True
                skipped += 1
                continue
            if had and not pack_is_new:
                skipped += 1
                continue
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(txt, encoding="utf-8")
            from core.forms import taxonomy as _tx
            _tx.meta_path().unlink(missing_ok=True)
            tax_took = True
            updated += 1 if had else 0
            added += 0 if had else 1
            continue
        if nm.endswith(".xfm"):
            code = nm[:-4]
            mine = fstore.load_xfm(code)
            when = str(f.get("fetched") or "") or pack_at
            if mine is None:
                r = fstore.replace_krx(code, str(f.get("ver") or ""), txt, fetched=when)
                added += 1 if r.get("ok") else 0
                continue
            if mine == txt or not form_is_newer(f, fstore.krx_held(code), pack_is_new):
                skipped += 1
                continue
            r = fstore.replace_krx(code, str(f.get("ver") or ""), txt, fetched=when)
            updated += 1 if r.get("ok") else 0
    if tax_took and tax_day:
        from core.forms import taxonomy as _tx
        if not _tx.meta_path().is_file():
            _tx.set_dated(tax_day)
    d = _state()
    d.setdefault("references", {})[sid] = {"version": got.get("version"), "at": time.strftime("%Y-%m-%dT%H:%M:%S")}
    _save_state(d)
    return {"ok": True, "added": added, "skipped": skipped, "updated": updated}


EXCHANGE: dict = {"running": False, "step": "", "result": {}, "error": ""}
_EXCHANGE_WORD = {"taxonomy": "분류표", "forms": "정의"}
AUTO_RETRY_SECONDS = 20 * 3600


def take_kind(what: str, only_new: bool = False, items: list | None = None) -> dict:
    word = _EXCHANGE_WORD.get(what)
    if not word:
        raise HTTPException(400, f"모르는 기준정보입니다: {what}")
    if items is None:
        out = _call("manifest", install=_install_id())
        if not out.get("ok"):
            raise HTTPException(502, str(out.get("error") or "목록을 받지 못했습니다"))
        items = out.get("items") or []
    hits = newest_set([x for x in items
                       if x.get("kind") == "reference" and word in str(x.get("name") or "") and x.get("skill_id")])
    seen = _state().get("references") or {}
    added = skipped = updated = 0
    for h in hits:
        if only_new and str((seen.get(h["skill_id"]) or {}).get("version")) == str(h.get("version")):
            continue
        got = reference_take({"skill_id": h["skill_id"], "updated": h.get("updated")})
        added += int(got.get("added") or 0)
        skipped += int(got.get("skipped") or 0)
        updated += int(got.get("updated") or 0)
    return {"ok": True, "found": len(hits), "added": added, "skipped": skipped, "updated": updated}


@router.post("/exchange/take")
def exchange_take(payload: dict = Body(...)):
    what = str((payload or {}).get("what") or "").strip()
    if EXCHANGE["running"]:
        raise HTTPException(409, "이미 받는 중입니다")
    EXCHANGE.update(running=True, step=what, error="")
    try:
        return take_kind(what)
    finally:
        EXCHANGE["running"] = False


@router.get("/exchange/status")
def exchange_status():
    from core.forms import store as fstore
    return {"ok": True, "running": bool(EXCHANGE["running"]), "step": EXCHANGE["step"],
            "error": EXCHANGE["error"], "result": EXCHANGE["result"],
            "forms": len(fstore.krx_index() or {}),
            "taxonomy_user": (home() / "catalog" / "krx_taxonomy.json").is_file()}


def auto_take_exchange() -> dict:
    from core.forms import store as fstore
    if EXCHANGE["running"]:
        return {"skipped": "running"}
    held = bool(fstore.krx_index())
    have_tax = (home() / "catalog" / "krx_taxonomy.json").is_file()
    st = _state()
    from core.forms import taxonomy as _tx
    backfill = have_tax and not _tx.meta_path().is_file() and not st.get("tax_date_backfill")
    if not backfill and time.time() - float(st.get("exchange_auto_last") or 0) < AUTO_RETRY_SECONDS:
        return {"skipped": "recent"}
    st["exchange_auto_last"] = time.time()
    if backfill:
        st["tax_date_backfill"] = time.strftime("%Y-%m-%dT%H:%M:%S")
    _save_state(st)
    EXCHANGE.update(running=True, step="taxonomy", error="", result={})
    res: dict = {}
    try:
        out = _call("manifest", install=_install_id())
        if not out.get("ok"):
            raise HTTPException(502, str(out.get("error") or "목록을 받지 못했습니다"))
        items = out.get("items") or []
        res["taxonomy"] = take_kind("taxonomy", only_new=have_tax and not backfill, items=items)
        EXCHANGE["step"] = "forms"
        res["forms"] = take_kind("forms", only_new=held, items=items)
        EXCHANGE["result"] = res
    except Exception as e:
        EXCHANGE["error"] = str(getattr(e, "detail", e))[:120]
    finally:
        EXCHANGE["running"] = False
    return res


def _push_usage() -> None:
    try:
        d = _state()
        sent = d.get("sent") or {}
        items, now = [], {}
        for s in sk.list_skills():
            sid = str(s.get("from_catalog") or "")
            if not sid:
                continue
            uses = int(s.get("uses") or 0)
            now[sid] = uses
            delta = uses - int(sent.get(sid) or 0)
            if delta > 0:
                items.append({"skill_id": sid, "count": delta})
        if not items:
            return
        r = _call("usage", {"install": _install_id(), "items": items})
        if r.get("ok"):
            d["sent"] = {**sent, **now}
            _save_state(d)
    except Exception:
        pass


LOG_PACKED_MAX = 1_900_000
LOG_PIECE = 8_000_000


def _log_pieces(text: str) -> list[str]:
    from core.contrib import logs as lg
    limit = LOG_PIECE
    while True:
        parts = lg.split_text(text, limit)
        packed = [base64.b64encode(gzip.compress(p.encode("utf-8"), 9)).decode("ascii")
                  for p in parts]
        if all(len(x) <= LOG_PACKED_MAX for x in packed) or limit < 50_000:
            return packed
        limit //= 2


@router.get("/logs")
def logs_list():
    from core.contrib import logs as lg
    rows = lg.list_logs(home(), (_state().get("logs_sent") or {}))
    counts = {k: 0 for k in lg.KINDS}
    for r in rows:
        counts[r["kind"]] += 1
    return {"ok": True, "items": rows, "kinds": lg.KINDS, "counts": counts}


def _log_options(payload: dict | None) -> dict:
    from core.contrib import redact as rd
    o = (payload or {}).get("options")
    o = o if isinstance(o, dict) else {}
    return {"company": bool(o.get("company", True)), "address": bool(o.get("address", True)),
            "words": rd.clean_words(o.get("words"))}


def _bundle(v) -> str:
    import re as _re
    s = str(v or "")
    return s if _re.fullmatch(r"[A-Za-z0-9_]{6,40}", s) else ""


@router.post("/logs/scan")
def logs_scan(payload: dict = Body(...)):
    from core.contrib import logs as lg
    from core.contrib import redact as rd
    rel = str((payload or {}).get("id") or "")
    try:
        prep = lg.prepare(home(), rel, _log_options(payload))
    except ValueError as e:
        raise HTTPException(400, str(e))
    return {"ok": True, "id": rel, "size": prep["size"], "redacted": prep["redacted"],
            "truncated": prep["truncated"], "report": lg.merge_reports([prep["report"]]),
            "cats": [{"id": c, "label": rd.CATS[c], "always": c in rd.ALWAYS} for c in rd.CATS],
            "has_company": bool(rd.machine_identity().get("company"))}


@router.post("/logs/preview")
def logs_preview(payload: dict = Body(...)):
    from fastapi.responses import PlainTextResponse
    from core.contrib import logs as lg
    rel = str((payload or {}).get("id") or "")
    try:
        prep = lg.prepare(home(), rel, _log_options(payload))
    except ValueError as e:
        raise HTTPException(400, str(e))
    return PlainTextResponse(prep["text"])


IMAGE_B64_MAX = 1_800_000
IMAGE_MAX_COUNT = 12
IMAGE_TYPES = ("image/png", "image/jpeg", "image/webp", "image/gif")
NOTE_MAX = 20_000


@router.post("/logs/feedback")
def logs_feedback(payload: dict = Body(...)):
    import platform
    from core.contrib import redact as rd
    payload = payload or {}
    fb = _bundle(payload.get("fb"))
    if not fb:
        raise HTTPException(400, "묶음 이름이 맞지 않습니다.")
    note = str(payload.get("note") or "").strip()[:NOTE_MAX]
    images = [x for x in (payload.get("images") or []) if isinstance(x, dict)][:IMAGE_MAX_COUNT]
    if not note and not images:
        raise HTTPException(400, "의견이 비었습니다.")
    for x in images:
        if str(x.get("mime") or "") not in IMAGE_TYPES:
            raise HTTPException(400, "그림 파일만 보낼 수 있습니다(png · jpg · webp · gif).")
        if len(str(x.get("b64") or "")) > IMAGE_B64_MAX:
            raise HTTPException(400, "그림이 너무 큽니다.")
    if note:
        rules = [r for r in rd.plan(options={"company": False, "address": False}) if r[0] in ("key", "user")]
        for _cat, rx, repl in rules:
            note, _ = rd._sub(rx, repl, note, [], lambda *_a: None)
    logs = [str(x).replace("\\", "/").strip("/")[:300] for x in (payload.get("logs") or [])][:200]
    from server.version import version as _ver
    out = _call("lognote", {"install": _install_id(), "fb": fb, "note": note, "logs": logs,
                            "images": len(images), "version": _ver(),
                            "os": f"{platform.system()} {platform.release()}"})
    if not out.get("ok"):
        raise HTTPException(400, str(out.get("error") or "의견을 보내지 못했습니다"))
    sent = 0
    for i, x in enumerate(images, 1):
        got = _call("logimg", {"install": _install_id(), "fb": fb, "n": i, "mime": str(x.get("mime")),
                               "b64": str(x.get("b64"))})
        if not got.get("ok"):
            raise HTTPException(400, f"그림 {i}/{len(images)}에서 멈췄습니다 · "
                                     f"{got.get('error') or '보내지 못했습니다'}")
        sent += 1
    return {"ok": True, "fb": fb, "note": bool(note), "images": sent}


@router.post("/logs/send")
def logs_send(payload: dict = Body(...)):
    from core.contrib import logs as lg
    rel = str((payload or {}).get("id") or "")
    try:
        prep = lg.prepare(home(), rel, _log_options(payload))
    except ValueError as e:
        raise HTTPException(400, str(e))
    kind = lg._kind_of(rel.replace("\\", "/").strip("/")) or "system"
    pieces = _log_pieces(prep["text"])
    total = len(pieces)
    name = rel.replace("\\", "/").strip("/")
    fb = _bundle((payload or {}).get("fb"))
    for i, gz in enumerate(pieces, 1):
        out = _call("log", {
            "install": _install_id(), "kind": kind, "name": name, "fb": fb,
            "part": i, "parts": total, "size": prep["size"], "sha": prep["sha"],
            "redacted": prep["redacted"], "truncated": prep["truncated"], "gz": gz})
        if not out.get("ok"):
            raise HTTPException(400, f"{i}/{total} 조각에서 멈췄습니다 · "
                                     f"{out.get('error') or '보내지 못했습니다'}")
    d = _state()
    sent = d.get("logs_sent") or {}
    sent[name] = prep["mark"]
    d["logs_sent"] = sent
    _save_state(d)
    return {"ok": True, "id": name, "parts": total, "redacted": prep["redacted"],
            "truncated": prep["truncated"], "mark": prep["mark"]}
