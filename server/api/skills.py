from __future__ import annotations

from fastapi import APIRouter, Body, HTTPException, Request

from core.skills import store as sk
from server import skills_hook

router = APIRouter(prefix="/api/skills", tags=["skills"])


def _brief(s: dict) -> dict:
    return {"name": s.get("name"), "when_to_use": s.get("when_to_use", ""),
            "tools": s.get("tools") or [], "version": s.get("version", 1),
            "uses": s.get("uses", 0), "updated": s.get("updated", ""),
            "why": s.get("why", ""), "sources": s.get("sources") or [],
            "bundled": bool(s.get("bundled")),
            "from_catalog": s.get("from_catalog", ""),
            "risk": s.get("risk", ""), "refs": s.get("refs") or []}


@router.get("")
def list_all():
    return {"ok": True,
            "skills": [_brief(s) for s in sk.list_skills()],
            "pending": [_brief(s) for s in sk.list_skills(pending=True)],
            "settings": skills_hook.settings()}


@router.get("/{name}")
def get_one(name: str, pending: bool = False):
    s = sk.get(name, pending=pending)
    if not s:
        raise HTTPException(404, "그런 스킬이 없습니다.")
    return {"ok": True, **_brief(s), "body": s.get("body", "")}


@router.post("/upload")
async def upload(request: Request):
    form = await request.form()
    up = form.get("file")
    if up is None or not getattr(up, "filename", ""):
        raise HTTPException(400, "마크다운 파일(.md)을 올려 주세요.")
    from pathlib import Path as _P
    fname = _P(str(up.filename)).name
    if not fname.lower().endswith((".md", ".markdown", ".txt")):
        raise HTTPException(400, f"마크다운 파일만 받습니다 — 받은 것: {fname}")
    text = (await up.read()).decode("utf-8", errors="replace")
    if not text.strip():
        raise HTTPException(400, "파일이 비어 있습니다.")
    meta = sk._parse(text)
    meta.setdefault("name", _P(fname).stem)
    if not meta.get("when_to_use"):
        meta["when_to_use"] = str(form.get("when_to_use") or "").strip()
    meta["sources"] = ["업로드"]
    p = sk.save(meta, pending=not skills_hook.settings()["auto"])
    return {"ok": True, "name": meta["name"], "path": str(p),
            "pending": not skills_hook.settings()["auto"]}


@router.post("/settings")
def set_settings(payload: dict = Body(default={})):
    return {"ok": True, "settings": skills_hook.save_settings(payload or {})}


@router.post("/{name}/adopt")
def adopt(name: str):
    s = sk.adopt(name)
    if not s:
        raise HTTPException(404, "대기 중인 스킬이 아닙니다.")
    return {"ok": True, **_brief(s)}


@router.post("/{name}/drop")
def drop(name: str):
    return {"ok": sk.drop(name)}


@router.post("/{name}/remove")
def remove(name: str):
    r = sk.remove(name)
    if not r["ok"]:
        raise HTTPException(400, r["reason"])
    return r


@router.post("/review")
def review(payload: dict = Body(default={})):
    tid = str((payload or {}).get("tid") or "").strip()
    if not tid:
        raise HTTPException(400, "검토할 작업(tid)이 필요합니다.")
    import json
    from server.api.works import _load
    try:
        w = _load(tid)
    except Exception:
        raise HTTPException(404, "그런 작업이 없습니다.")
    logs = sorted((sk.home() / "logs").glob(f"{tid}*.log"))
    if not logs:
        raise HTTPException(400, "실행 로그가 없어 검토할 수 없습니다.")
    ws = w.get("workspace") or str(sk.home() / "workspace")
    instr = w.get("question") or w.get("title") or ""
    last = [a for a in (w.get("activity") or []) if a.get("role") == "system"]
    out = skills_hook.review_now(tid, str(logs[-1]), instr,
                                 (last[-1]["text"] if last else ""), ws, force=True)
    if not out.get("ok"):
        raise HTTPException(400, out.get("reason") or "검토에 실패했습니다.")
    _ = json
    return out


def _install_skill_files(picked: dict, label: str) -> dict:
    import re as _re
    from pathlib import Path as _P

    from core.contrib import incoming as _inc
    bad, warns = [], []
    for rel, blob in picked.items():
        try:
            got = _inc.inspect(blob.decode("utf-8", errors="replace"))
        except Exception:
            continue
        kinds = {h["what"] for h in got.get("block") or []}
        hard = kinds & {"지우기", "검사 우회"}
        if {"비밀 읽기", "밖으로 보내기"} <= kinds:
            hard |= {"비밀 읽기", "밖으로 보내기"}
        if hard:
            bad.append(f"{rel}: " + " · ".join(sorted(hard))[:120])
        for what in sorted(kinds - hard):
            warns.append(f"{rel}: {what} 언급")
        for h in got.get("warn") or []:
            warns.append(f"{rel}: {h['what']}")
    if bad:
        raise HTTPException(422, f"{label} 설치 제한(위험 코드): " + " / ".join(bad[:3]))
    head = picked["SKILL.md"].decode("utf-8", errors="replace")
    m = _re.search(r"^name:\s*([\w가-힣.-]+)", head, _re.M)
    slug = _re.sub(r"[^\w가-힣.-]+", "-",
                   (m.group(1) if m else _P(label).stem)).strip("-")[:60]
    if not slug:
        raise HTTPException(400, "스킬 이름을 읽을 수 없습니다.")
    dst = _agent_dir() / slug
    dst.mkdir(parents=True, exist_ok=True)
    for rel, blob in picked.items():
        f = dst / rel
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_bytes(blob)
    return {"ok": True, "name": slug, "files": len(picked),
            "warns": sorted(set(warns))[:10]}


def _gh_parse(url: str):
    import re as _re
    u = (url or "").strip().rstrip("/")
    u = _re.sub(r"^https?://(www\.)?github\.com/", "", u)
    u = _re.sub(r"\.git$", "", u)
    m = _re.match(r"^([\w.-]+)/([\w.-]+)(?:/(?:tree|blob)/([^/]+))?(?:/(.*))?$", u)
    if not m:
        raise HTTPException(400, "GitHub 주소가 아닙니다 — owner/repo 꼴로 적어 주세요.")
    owner, repo, branch, sub = m.groups()
    sub = (sub or "").strip("/")
    if sub.endswith("SKILL.md"):
        sub = sub[: -len("SKILL.md")].strip("/")
    return owner, repo, branch, sub


def _gh_json(url: str):
    import json as _json
    import urllib.request as _rq
    req = _rq.Request(url, headers={"User-Agent": "KINDart",
                                    "Accept": "application/vnd.github+json"})
    try:
        with _rq.urlopen(req, timeout=20) as r:
            return _json.loads(r.read().decode("utf-8"))
    except Exception as e:
        raise HTTPException(502, f"GitHub 조회 실패: {e}")


def _gh_raw(owner: str, repo: str, branch: str, path: str) -> bytes:
    import urllib.parse as _up
    import urllib.request as _rq
    url = (f"https://raw.githubusercontent.com/{owner}/{repo}/{branch}/"
           + _up.quote(path))
    req = _rq.Request(url, headers={"User-Agent": "KINDart"})
    try:
        with _rq.urlopen(req, timeout=30) as r:
            return r.read()
    except Exception as e:
        raise HTTPException(502, f"파일을 받지 못했습니다({path}): {e}")


def _gh_tree(owner: str, repo: str, branch: str | None):
    if not branch:
        info = _gh_json(f"https://api.github.com/repos/{owner}/{repo}")
        branch = info.get("default_branch") or "main"
    t = _gh_json(f"https://api.github.com/repos/{owner}/{repo}"
                 f"/git/trees/{branch}?recursive=1")
    paths = [(x["path"], int(x.get("size") or 0))
             for x in t.get("tree") or [] if x.get("type") == "blob"]
    if not paths:
        raise HTTPException(404, "저장소에서 파일을 찾지 못했습니다.")
    return branch, paths


_FETCH_CAP = 2_000_000


def _gh_install_one(owner, repo, branch, skill_dir, paths) -> dict:
    from pathlib import Path as _P
    pref = skill_dir + "/" if skill_dir else ""
    members = [(p, n) for p, n in paths if p.startswith(pref)]
    total = sum(n for _, n in members)
    if total > _FETCH_CAP:
        raise HTTPException(413, f"스킬이 너무 큽니다({total:,}바이트).")
    picked = {}
    for p, _n in members:
        rel = p[len(pref):]
        if not rel or rel.startswith("."):
            continue
        picked[rel] = _gh_raw(owner, repo, branch, p)
    if "SKILL.md" not in picked:
        raise HTTPException(400, "SKILL.md 가 없습니다 — 스킬 폴더가 아닙니다.")
    label = _P(skill_dir).name or repo
    return _install_skill_files(picked, label)


@router.post("/agent/fetch")
def agent_skill_fetch(payload: dict = Body(default={})):
    url = str((payload or {}).get("url") or "").strip()
    name = str((payload or {}).get("name") or "").strip()
    if not url:
        raise HTTPException(400, "GitHub 주소를 적어 주세요.")
    owner, repo, branch, sub = _gh_parse(url)
    branch, paths = _gh_tree(owner, repo, branch)
    pathset = {p for p, _ in paths}
    probe = (sub + "/SKILL.md").lstrip("/")
    if probe in pathset:
        return _gh_install_one(owner, repo, branch, sub, paths)
    import posixpath as _pp
    pref = sub + "/" if sub else ""
    dirs = sorted({_pp.dirname(p) for p in pathset
                   if p.startswith(pref) and _pp.basename(p) == "SKILL.md"})
    if not dirs:
        raise HTTPException(404, "이 주소에서 스킬(SKILL.md)을 찾지 못했습니다.")
    if name:
        hit = [d for d in dirs if _pp.basename(d) == name]
        if not hit:
            raise HTTPException(404, f"모음에 {name} 이 없습니다.")
        return _gh_install_one(owner, repo, branch, hit[0], paths)
    if len(dirs) == 1:
        return _gh_install_one(owner, repo, branch, dirs[0], paths)
    return {"ok": True, "collection": True,
            "skills": [{"name": _pp.basename(d), "path": d} for d in dirs]}


def _agent_dir():
    from core.config import home
    d = home() / "agent_skills"
    d.mkdir(parents=True, exist_ok=True)
    return d


@router.get("/agent/list")
def agent_skills_list():
    import re as _re
    import sys as _sys
    from pathlib import Path as _P
    out = []
    base = _P(getattr(_sys, "_MEIPASS", _P(__file__).resolve().parents[2]))
    for kind, root in (("기본포함", base / "data" / "agent_skills"),
                       ("추가", _agent_dir())):
        if not root.is_dir():
            continue
        for d in sorted(root.iterdir()):
            f = d / "SKILL.md"
            if not (d.is_dir() and f.is_file()):
                continue
            head = f.read_text(encoding="utf-8", errors="replace")[:2000]
            m = _re.search(r"^description:\s*(.+)$", head, _re.M)
            out.append({"name": d.name, "kind": kind,
                        "desc": (m.group(1).strip() if m else "")[:160],
                        "files": sum(1 for _ in d.rglob("*") if _.is_file())})
    return {"ok": True, "skills": out}


@router.post("/agent/upload")
async def agent_skill_upload(request: Request):
    import io as _io
    import re as _re
    import zipfile as _zf
    from pathlib import Path as _P

    from core.contrib import incoming as _inc
    form = await request.form()
    up = form.get("file")
    if up is None or not getattr(up, "filename", ""):
        raise HTTPException(400, "SKILL.md 또는 zip 을 올려 주세요.")
    fname = _P(str(up.filename)).name
    data = await up.read()
    files: dict[str, bytes] = {}
    if fname.lower().endswith(".zip"):
        try:
            z = _zf.ZipFile(_io.BytesIO(data))
        except Exception:
            raise HTTPException(400, "zip 을 열 수 없습니다.")
        for n in z.namelist():
            if n.endswith("/") or n.startswith("__MACOSX"):
                continue
            rel = _P(n)
            if rel.is_absolute() or ".." in rel.parts:
                raise HTTPException(400, f"경로가 이상합니다: {n}")
            files[str(rel)] = z.read(n)
    elif fname.lower().endswith((".md", ".markdown")):
        files["SKILL.md"] = data
    else:
        raise HTTPException(400, f"SKILL.md 또는 zip 만 받습니다 — 받은 것: {fname}")
    skill_keys = [k for k in files if _P(k).name == "SKILL.md"]
    if not skill_keys:
        raise HTTPException(400, "SKILL.md 가 없습니다 — 스킬 패키지가 아닙니다.")
    root = str(_P(skill_keys[0]).parent)
    picked = {str(_P(k).relative_to(root)) if root != "." else k: v
              for k, v in files.items()
              if root == "." or str(_P(k)).startswith(root)}
    return _install_skill_files(picked, fname)


@router.post("/agent/{name}/remove")
def agent_skill_remove(name: str):
    import shutil as _sh
    from pathlib import Path as _P
    d = _agent_dir() / _P(name).name
    if not d.is_dir():
        raise HTTPException(404, "그 스킬이 없습니다.")
    _sh.rmtree(d)
    return {"ok": True}
