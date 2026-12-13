from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import threading
import uuid
import urllib.request
from pathlib import Path

from fastapi import APIRouter, Body, HTTPException, Request, BackgroundTasks

from server.version import DEV, is_release, newer, version

router = APIRouter(prefix="/api/update", tags=["update"])


def _self_path() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve()
    return Path(sys.argv[0]).resolve()


CHECK_EVERY = 24 * 3600


def _cache_path() -> Path:
    from core.config import home
    return home() / "update_check.json"


def _server_url() -> str:
    from server.api.contrib import _server
    return _server()


def _cached() -> dict | None:
    try:
        import json
        import time
        d = json.loads(_cache_path().read_text(encoding="utf-8"))
        if d.get("server") != _server_url():
            return None
        if time.time() - float(d.get("ts") or 0) < CHECK_EVERY:
            got = d.get("got") or {}
            got["local"] = version()
            got["path"] = str(_self_path())
            got["update"] = newer(str(got.get("remote") or ""), got["local"])
            return got
    except Exception:
        pass
    return None


def _remember(got: dict) -> None:
    try:
        import json
        import time
        _cache_path().write_text(
            json.dumps({"ts": time.time(), "server": _server_url(), "got": got}, ensure_ascii=False),
            encoding="utf-8")
    except Exception:
        pass


def _with_restart(d: dict) -> dict:
    d["restart"] = bool(is_release() and getattr(sys, "frozen", False))
    return d


@router.get("/check")
def check(force: bool = False):
    return _with_restart(_check(force))


def _check(force: bool = False):
    if not force:
        c = _cached()
        if c is not None:
            return c
    local = version()
    out = {"ok": True, "local": local, "release": is_release(),
           "path": str(_self_path()), "remote": "", "url": "", "notes": "",
           "update": False, "note": ""}
    if not is_release():
        out["note"] = "개발본이라 업데이트를 확인하지 않습니다"
        return out
    try:
        from server.api.contrib import _call
        got = _call("version")
    except HTTPException as e:
        out["note"] = str(getattr(e, "detail", "확인하지 못했습니다"))
        return out
    except Exception:
        out["note"] = "확인하지 못했습니다"
        return out
    out["remote"] = str(got.get("version") or "")
    out["url"] = str(got.get("url") or "")
    out["notes"] = str(got.get("notes") or "")
    out["source"] = str(got.get("source") or "")
    if os.name == "nt":
        want = got.get("win")
    elif sys.platform.startswith("linux"):
        want = got.get("linux")
    else:
        want = got.get("mac")
    out["asset"] = int(want or 0)
    out["update"] = newer(out["remote"], local)
    if not (out["update"] and not out["asset"] and not out["url"]):
        _remember(out)
    return out


@router.get("/link")
def link():
    from server.api.contrib import _call
    d = check()
    if not d.get("url") and not d.get("asset"):
        d = check(force=True)
    if d.get("url"):
        return {"ok": True, "url": d["url"]}
    if not d.get("asset"):
        raise HTTPException(400, "받을 파일이 없습니다")
    got = _call("download", asset=str(d["asset"]))
    if not got.get("ok") or not got.get("url"):
        raise HTTPException(400, str(got.get("error") or "받는 주소를 얻지 못했습니다"))
    return {"ok": True, "url": got["url"]}


@router.post("/reveal")
def reveal(payload: dict = Body(default={})):
    p = _self_path()
    d = p.parent
    if not d.is_dir():
        raise HTTPException(400, f"폴더를 찾을 수 없습니다: {d}")
    try:
        if sys.platform == "darwin":
            subprocess.Popen(["open", "-R", str(p)])
        elif os.name == "nt":
            subprocess.Popen(["explorer", "/select,", str(p)])
        else:
            subprocess.Popen(["xdg-open", str(d)])
    except Exception as e:
        raise HTTPException(400, f"폴더를 열지 못했습니다: {type(e).__name__}")
    return {"ok": True, "path": str(p), "dir": str(d)}


MIN_SIZE = 5 * 1024 * 1024
DOWNLOAD_TIMEOUT = 600


_APPLY_LOCK = threading.Lock()


def _remove_if_available(path: Path) -> None:
    try:
        path.unlink(missing_ok=True)
    except OSError:
        pass


def sweep_old() -> None:
    import re
    me = _self_path()
    pattern = re.compile(re.escape(me.name) + r"\.old(?:\.[0-9a-f]{32})?$")
    try:
        for path in me.parent.iterdir():
            if pattern.fullmatch(path.name) and path.is_file():
                _remove_if_available(path)
    except OSError:
        pass


@router.post("/shutdown")
def shutdown(payload: dict = Body(default={}), request: Request = None, background_tasks: BackgroundTasks = None):
    from core import execution
    stop = getattr(request.app.state, 'request_shutdown', None) if request else None
    if not stop or background_tasks is None:
        raise HTTPException(400, "소스로 실행한 서버는 터미널에서 종료하세요.")
    if not bool(payload.get("force")):
        try:
            execution.begin_update()
        except execution.BusyError as exc:
            raise HTTPException(409, str(exc)) from exc
    background_tasks.add_task(stop)
    return {"ok": True, "version": version()}


@router.post("/apply")
def apply(payload: dict = Body(default={}), request: Request = None, background_tasks: BackgroundTasks = None):
    if not _APPLY_LOCK.acquire(blocking=False):
        raise HTTPException(409, "업데이트 진행 중입니다. 완료될 때까지 기다리세요.")
    from core import execution
    restarting = False
    paused = False
    try:
        try:
            execution.begin_update()
            paused = True
        except execution.BusyError as exc:
            raise HTTPException(409, str(exc)) from exc
        result = _apply()
        restart = getattr(request.app.state, 'request_restart', None) if request else None
        if restart and background_tasks is not None:
            background_tasks.add_task(restart)
            restarting = True
        result['restarting'] = restarting
        result['note'] = ('새 버전으로 다시 시작 중입니다. 브라우저는 그대로 두세요.' if restarting else
                          '파일 교체 완료. KINDart 서버가 실행 중인 터미널에서 프로그램을 종료한 뒤 새 실행파일을 여세요. 브라우저를 닫는 것만으로는 종료되지 않습니다.')
        return result
    finally:
        if paused and not restarting:
            execution.end_update()
        _APPLY_LOCK.release()


def _apply():
    if not is_release():
        raise HTTPException(400, "개발본은 교체하지 않습니다.")
    d = check()
    if not d.get("update"):
        raise HTTPException(400, "새 버전이 없습니다.")
    url = d.get("url") or link().get("url")
    if not url:
        raise HTTPException(400, "받는 주소를 얻지 못했습니다.")

    me = _self_path()
    old = me.with_name(me.name + ".old." + uuid.uuid4().hex)
    try:
        fd, filename = tempfile.mkstemp(prefix=me.name + ".new.", dir=me.parent)
    except OSError as exc:
        raise HTTPException(409, "실행파일 폴더에 쓸 수 없습니다. 폴더 권한을 확인하거나 업데이트 받기로 파일을 저장하세요.") from exc
    new = Path(filename)
    try:
        try:
            with os.fdopen(fd, "wb") as f, urllib.request.urlopen(url, timeout=DOWNLOAD_TIMEOUT) as r:
                shutil.copyfileobj(r, f, 1024 * 256)
        except Exception as exc:
            raise HTTPException(502, f"업데이트 파일을 받지 못했습니다: {type(exc).__name__}") from exc
        size = new.stat().st_size
        if size < MIN_SIZE:
            raise HTTPException(502, f"받은 파일이 너무 작습니다({size:,}B). 다시 시도하세요.")
        if os.name != "nt":
            new.chmod(me.stat().st_mode | 0o111)
        try:
            me.rename(old)
        except OSError as exc:
            raise HTTPException(409, "실행파일을 교체할 수 없습니다. 다른 KINDart 실행 창을 종료한 뒤 다시 시도하세요. 계속 실패하면 업데이트 받기로 저장하고 KINDart를 종료한 뒤 교체하세요.") from exc
        try:
            new.rename(me)
        except OSError as exc:
            try:
                old.rename(me)
            except OSError as rollback:
                raise HTTPException(500, f"실행파일 복구에 실패했습니다. KINDart를 종료한 뒤 폴더 열기에서 {old.name}을 {me.name}으로 바꾸세요. 이전 파일은 보존했습니다.") from rollback
            raise HTTPException(409, "새 파일을 배치하지 못해 이전 파일을 복구했습니다. KINDart를 종료한 뒤 직접 받은 파일로 교체하세요.") from exc
        return {"ok": True, "version": d.get("remote"), "size": size, "path": str(me),
                "note": "업데이트했습니다. KINDart를 종료한 뒤 다시 실행하세요."}
    finally:
        _remove_if_available(new)


def _updates_path() -> Path:
    return Path(__file__).resolve().parents[1] / "ui" / "updates.md"


def parse_updates(text: str) -> list[dict]:
    import re
    out: list[dict] = []
    cur = None
    for raw in text.splitlines():
        line = raw.strip()
        m = re.match(r"^##\s*(v[\d.]+)\s*[·\-]?\s*(.*)$", line)
        if m:
            cur = {"version": m.group(1), "date": m.group(2).strip(), "sections": []}
            out.append(cur)
            continue
        if cur is None or not line or line.startswith("<!--") or line.startswith("#"):
            continue
        t = re.match(r"^\[(.+)\]$", line)
        if t:
            cur["sections"].append({"title": t.group(1), "items": []})
            continue
        if line.startswith("- "):
            if not cur["sections"]:
                cur["sections"].append({"title": "", "items": []})
            cur["sections"][-1]["items"].append(line[2:].strip())
    return out


def _updates() -> list[dict]:
    try:
        return parse_updates(_updates_path().read_text(encoding="utf-8"))
    except OSError:
        return []


def notes_text(version_tag: str) -> str:
    for u in _updates():
        if u["version"] == version_tag:
            lines = []
            for s in u["sections"]:
                if s["title"]:
                    lines.append(f"[{s['title']}]")
                lines += [f"- {i}" for i in s["items"]]
            return "\n".join(lines)
    return ""


@router.get("/notes")
def update_notes():
    return {"ok": True, "local": version(), "items": _updates()}


def _seen_path() -> Path:
    from core.config import home
    return home() / "update_seen.json"


@router.get("/whatsnew")
def whats_new():
    import json
    local = version()
    prev = ""
    try:
        prev = json.loads(_seen_path().read_text(encoding="utf-8")).get("version", "")
    except Exception:
        try:
            prev = (json.loads(_cache_path().read_text(encoding="utf-8")).get("got") or {}).get("local", "")
        except Exception:
            prev = ""
    if not prev or not is_release() or not newer(local, prev):
        if not prev:
            _mark_seen(local)
        return {"ok": True, "show": False, "local": local}
    items = [u for u in _updates() if newer(u["version"], prev) and not newer(u["version"], local)]
    if not items:
        _mark_seen(local)
        return {"ok": True, "show": False, "local": local}
    return {"ok": True, "show": True, "local": local, "previous": prev, "items": items}


def _mark_seen(v: str) -> None:
    try:
        import json
        _seen_path().write_text(json.dumps({"version": v}, ensure_ascii=False), encoding="utf-8")
    except Exception:
        pass


@router.post("/whatsnew/seen")
def whats_new_seen():
    _mark_seen(version())
    return {"ok": True}
