from __future__ import annotations

def _kd_home():
    from core.runtime import home as _h
    return _h()


from core.knowledge_history import tracked
import json
import os
import re
import time
from pathlib import Path

MAX_BODY = 12_000
INDEX_LIMIT = 60


def home() -> Path:
    return _kd_home()


def skills_dir() -> Path:
    return home() / "skills"


BUNDLED_SKILLS = Path(__file__).resolve().parents[2] / "data" / "skills"


def _bundled_dir() -> Path:
    import sys as _sys
    base = getattr(_sys, "_MEIPASS", None)
    return Path(base) / "data" / "skills" if base else BUNDLED_SKILLS


def pending_dir() -> Path:
    return skills_dir() / "pending"


def slug(name: str) -> str:
    s = re.sub(r"[^\w가-힣 -]", "", str(name or "")).strip()
    s = re.sub(r"[\s_]+", "-", s)
    return (s or "skill")[:60]


_FM = re.compile(r"^---\n(.*?)\n---\n?(.*)$", re.S)


def _parse(text: str) -> dict:
    m = _FM.match(text)
    if not m:
        return {"body": text.strip()}
    meta: dict = {}
    for line in m.group(1).splitlines():
        if ":" not in line:
            continue
        k, v = line.split(":", 1)
        k, v = k.strip(), v.strip()
        if v.startswith("[") and v.endswith("]"):
            try:
                meta[k] = json.loads(v)
                continue
            except Exception:
                pass
        meta[k] = v
    for k in ("version", "uses"):
        if k in meta:
            try:
                meta[k] = int(str(meta[k]).strip())
            except Exception:
                meta[k] = 0 if k == "uses" else 1
    meta["body"] = m.group(2).strip()
    return meta


def _render(meta: dict) -> str:
    body = str(meta.get("body") or "")[:MAX_BODY]
    keys = ("name", "when_to_use", "tools", "version", "uses", "created", "updated",
            "sources", "why", "automatable", "script", "automation", "missing", "from_catalog",
            "risk", "tried", "refs", "no_candidate")
    lines = ["---"]
    for k in keys:
        v = meta.get(k)
        if v in (None, "", []):
            continue
        lines.append(f"{k}: {json.dumps(v, ensure_ascii=False) if isinstance(v, list) else v}")
    lines.append("---")
    return "\n".join(lines) + "\n\n" + body + "\n"


def _read(p: Path) -> dict | None:
    try:
        d = _parse(p.read_text(encoding="utf-8"))
    except Exception:
        return None
    d.setdefault("name", p.stem)
    d["file"] = str(p)
    d["pending"] = p.parent.name == "pending"
    return d


def is_bundled(name: str) -> bool:
    b = _bundled_dir() / f"{slug(name)}.md"
    return b.is_file()


def list_skills(pending: bool = False) -> list[dict]:
    d = pending_dir() if pending else skills_dir()
    out = [_read(p) for p in sorted(d.glob("*.md"))] if d.is_dir() else []
    out = [x for x in out if x]
    if pending:
        return out
    have = {str(x.get("name") or "") for x in out}
    bd = _bundled_dir()
    if bd.is_dir():
        for p in sorted(bd.glob("*.md")):
            x = _read(p)
            if x and str(x.get("name") or "") not in have:
                x["bundled"] = True
                out.append(x)
    for x in out:
        if is_bundled(str(x.get("name") or "")):
            x["bundled"] = True
    return out


_ABS_WS = re.compile(r"(?:[A-Za-z]:)?[\\/](?:[^\s`'\"]*?[\\/])*?\.kindart[\\/]workspace[\\/]?", re.I)


def _depersonalize(t: str) -> str:
    return _ABS_WS.sub("", t or "")


def get(name: str, pending: bool = False) -> dict | None:
    p = (pending_dir() if pending else skills_dir()) / f"{slug(name)}.md"
    d = _read(p) if p.is_file() else None
    if d is None and not pending:
        b = _bundled_dir() / f"{slug(name)}.md"
        d = _read(b) if b.is_file() else None
    if d and d.get("body"):
        d["body"] = _depersonalize(d["body"])
    return d


@tracked("skill", "스킬 저장")
def save(meta: dict, pending: bool = False) -> Path:
    d = pending_dir() if pending else skills_dir()
    d.mkdir(parents=True, exist_ok=True)
    now = time.strftime("%Y-%m-%d")
    meta.setdefault("created", now)
    meta["updated"] = now
    meta.setdefault("version", 1)
    meta.setdefault("uses", 0)
    if meta.get("body"):
        meta["body"] = _depersonalize(meta["body"])
    p = d / f"{slug(meta.get('name') or '')}.md"
    from core import fsatomic
    fsatomic.write_text(p, _render(meta))
    return p


def adopt(name: str) -> dict | None:
    cur = get(name, pending=True)
    if not cur:
        return None
    old = get(name)
    if old:
        try:
            cur["version"] = int(old.get("version") or 1) + 1
        except Exception:
            cur["version"] = 2
        cur["uses"] = old.get("uses") or 0
        cur["created"] = old.get("created") or cur.get("created")
    save(cur)
    drop(name)
    return get(name)


def drop(name: str) -> bool:
    p = pending_dir() / f"{slug(name)}.md"
    if p.is_file():
        p.unlink()
        return True
    return False


@tracked("skill", "스킬 삭제")
def remove(name: str) -> dict:
    p = skills_dir() / f"{slug(name)}.md"
    had = p.is_file()
    if is_bundled(name):
        return {"ok": False, "bundled": True,
                "reason": "기본 스킬이라 지울 수 없습니다"}
    if had:
        p.unlink()
    return {"ok": had, "bundled": False,
            "reason": "" if had else "그런 스킬이 없습니다"}


def bump_use(name: str) -> None:
    if not is_bundled(name):
        from core import fsatomic
        from core.knowledge_history import LOCK
        with LOCK:
            cur=get(name)
            if cur and not cur.get("bundled"):
                cur["uses"]=int(cur.get("uses",0))+1
                fsatomic.write_text(skills_dir()/(slug(name)+".md"),_render(cur))


def index_lines(question="") -> list[str]:
    out = []
    skills = list_skills()
    if question:
        from core.reuse import ranker
        score = ranker(question)
        skills = sorted(skills, key=lambda s: score(f"{s['name']} {s.get('when_to_use', '')}"), reverse=True)
    for s in skills:
        use = (s.get("when_to_use") or "").strip()
        out.append(f"- {s['name']}" + (f" — {use}" if use else ""))
    return out[:INDEX_LIMIT]


def index_prompt(question="") -> str:
    lines = index_lines(question)
    if not lines:
        return ""
    return ("[쓸 수 있는 스킬] 아래는 지난 작업에서 검증된 절차다. 해당하는 일이면 "
            "`use_skill` 로 본문을 꺼내 그대로 따르고, 없으면 평소대로 진행하라.\n"
            + "\n".join(lines))
