from __future__ import annotations

from pathlib import Path

MAX_FILE = 120_000
MAX_TOTAL = 150_000
MAX_FILES = 12

SKIP_DIRS = {".venv", "venv", "__pycache__", ".git", "node_modules",
             "cache", "out", "dart_docs", "attachments"}
BINARY_EXT = {".zip", ".xlsx", ".xls", ".pdf", ".png", ".jpg", ".jpeg", ".gif",
              ".gz", ".db", ".sqlite", ".parquet", ".pyc", ".so", ".dll"}
OUTPUT_EXT = {".csv", ".md", ".json", ".txt", ".tsv", ".html", ".xml"}


def _texty(p: Path) -> str:
    try:
        if p.stat().st_size > MAX_FILE:
            return ""
        raw = p.read_bytes()
    except Exception:
        return ""
    if b"\x00" in raw:
        return ""
    for enc in ("utf-8", "cp949", "euc-kr"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return ""


def candidates(skill: dict, workspace: Path) -> list[dict]:
    named = str(skill.get("script") or "").strip()
    out: list[dict] = []
    seen: set[str] = set()
    from core.config import home
    roots = [ref_dir(home(), str(skill.get("name") or ""))]
    roots += [workspace / "research" / str(rid) for rid in (skill.get("sources") or [])]
    for d in roots:
        if not d.is_dir():
            continue
        for p in sorted(d.rglob("*")):
            if p.is_symlink() or not p.is_file() or not p.resolve().is_relative_to(d.resolve()):
                continue
            if SKIP_DIRS & set(p.relative_to(d).parts[:-1]):
                continue
            ext = p.suffix.lower()
            if ext in BINARY_EXT or ext in OUTPUT_EXT:
                continue
            text = _texty(p)
            if not text.strip():
                continue
            rel = p.relative_to(d).as_posix()
            if rel in seen:
                continue
            seen.add(rel)
            out.append({"name": rel, "size": len(text),
                        "pick": rel == named or p.name == named,
                        "path": str(p)})

    out.sort(key=lambda x: (not x["pick"], x["size"]))
    return out


def read_picked(cands: list[dict], names: list[str]) -> tuple[list[dict], str]:
    unknown = set(names or []) - {c["name"] for c in cands}
    if unknown:
        raise ValueError("선택한 파일을 찾지 못했습니다: " + " · ".join(sorted(unknown)))
    want = [c for c in cands if c["name"] in set(names or [])]
    files, total, dropped = [], 0, []
    for c in want[:MAX_FILES]:
        text = _texty(Path(c["path"]))
        if not text:
            dropped.append(c["name"])
            continue
        if total + len(text) > MAX_TOTAL:
            dropped.append(c["name"])
            continue
        files.append({"name": c["name"], "text": text})
        total += len(text)
    if len(want) > MAX_FILES:
        dropped += [c["name"] for c in want[MAX_FILES:]]
    note = ("담지 못한 파일: " + " · ".join(dropped)) if dropped else ""
    if note:
        raise ValueError(note + ". 파일 구성을 수정한 뒤 다시 공유하세요.")
    return files, note


SETTINGS_FILE = "자동작업설정.json"


def ref_dir(home: Path, skill_name: str) -> Path:
    from core.skills.store import slug
    return home / "skills" / f"{slug(skill_name)}.참고"


def save_refs(home: Path, skill_name: str, files: list[dict]) -> list[str]:
    d = ref_dir(home, skill_name)
    d.mkdir(parents=True, exist_ok=True)
    from core.skills.package import safe_name
    from core import fsatomic
    selected = [(safe_name(f.get("name") or ""), str(f.get("text") or "")) for f in files or []]
    if len({name for name, _ in selected}) != len(selected):
        raise ValueError("참고 파일 경로가 중복되었습니다.")
    for name, _ in selected:
        if not (d / name).resolve().is_relative_to(d.resolve()):
            raise ValueError("참고 파일 경로가 폴더를 벗어납니다.")
    out = []
    for name, text in selected:
        p = d / name
        fsatomic.write_bytes(p, text.encode("utf-8"), mode=0o600)
        out.append(str(p))
    return out
