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

MAX_RUNS = 50


def home() -> Path:
    return _kd_home()


def root() -> Path:
    return home() / "automations"


def slug(name: str) -> str:
    s = re.sub(r"[^\w가-힣 -]", "", str(name or "")).strip()
    s = re.sub(r"[\s_]+", "-", s)
    return (s or "auto")[:60]


def dir_of(name: str) -> Path:
    return root() / slug(name)


def load(name: str) -> dict | None:
    d = dir_of(name)
    mf = d / "manifest.json"
    if not mf.is_file():
        return None
    try:
        m = json.loads(mf.read_text(encoding="utf-8"))
    except Exception:
        return None
    m["name"] = m.get("name") or d.name
    m["dir"] = str(d)
    m["has_code"] = (d / "run.py").is_file()
    m["runs"] = len(list((d / "runs").glob("*.json"))) if (d / "runs").is_dir() else 0
    last = last_run(name)
    m["last"] = last
    return m


def list_all() -> list[dict]:
    if not root().is_dir():
        return []
    out = [load(p.name) for p in sorted(root().iterdir()) if p.is_dir()]
    return [x for x in out if x]


@tracked("automation", "실행 조건 또는 코드 변경")
def save(meta: dict, code: str | None = None) -> Path:
    if code is not None:
        compile(code, "run.py", "exec")
    d = dir_of(meta.get("name") or "")
    d.mkdir(parents=True, exist_ok=True)
    (d / "runs").mkdir(exist_ok=True)
    meta = dict(meta)
    meta.setdefault("created", time.strftime("%Y-%m-%d"))
    meta["updated"] = time.strftime("%Y-%m-%d")
    meta.setdefault("params", [])
    meta.setdefault("schedule", "")
    meta.setdefault("enabled", True)
    meta.pop("dir", None)
    meta.pop("last", None)
    meta.pop("runs", None)
    meta.pop("has_code", None)
    (d / "manifest.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2),
                                     encoding="utf-8")
    if code is not None:
        (d / "run.py").write_text(code, encoding="utf-8")
    return d


@tracked("automation", "단계 구성 변경")
def save_pipeline(meta: dict, files: dict[str, str]) -> Path:
    for filename, source in files.items():
        compile(source, filename, "exec")
    meta = dict(meta)
    meta["pipeline"] = [n for n in (meta.get("pipeline") or []) if n in files]
    d = save.__wrapped__(meta)
    sd = d / "scripts"
    sd.mkdir(exist_ok=True)
    from core import fsatomic
    for n, code in files.items():
        fsatomic.write_text(stage_path(meta['name'], n), code)
    return d


def stage_path(name: str, stage: str) -> Path:
    base = (dir_of(name) / "scripts").resolve()
    path = (base / stage).resolve()
    if not path.is_relative_to(base):
        raise ValueError('실행 파일이 자동 작업 폴더를 벗어납니다.')
    return path


def stage_code(name: str, stage: str) -> str:
    p = stage_path(name, stage)
    try:
        return p.read_text(encoding="utf-8")
    except OSError:
        return ""


@tracked("automation", "단계 코드 수정")
def save_stage(name: str, stage: str, code: str) -> None:
    from core import fsatomic
    fsatomic.write_text(stage_path(name, stage), code)


def backup_code(name: str, stage: str = "") -> Path | None:
    src = stage_path(name, stage) if stage else (dir_of(name) / "run.py")
    if not src.is_file():
        return None
    d = dir_of(name) / "versions"
    d.mkdir(parents=True, exist_ok=True)
    tag = Path(stage).stem if stage else "run"
    stamp = time.strftime("%Y%m%d%H%M%S")
    dst = d / f"{tag}_{stamp}.py"
    n = 1
    while dst.exists():
        dst = d / f"{tag}_{stamp}_{n}.py"
        n += 1
    dst.write_text(src.read_text(encoding="utf-8", errors="replace"), encoding="utf-8")
    for old in sorted(d.glob(f"{tag}_*.py"))[:-10]:
        old.unlink(missing_ok=True)
    return dst


def versions(name: str) -> list[dict]:
    d = dir_of(name) / "versions"
    if not d.is_dir():
        return []
    out = []
    for p in sorted(d.glob("*.py"), key=lambda x: x.stat().st_mtime, reverse=True):
        tag, ts = _split_version(p.stem)
        out.append({"file": p.name, "ts": ts,
                    "stage": "" if tag == "run" else tag,
                    "size": p.stat().st_size})
    return out


def _split_version(stem: str) -> tuple[str, str]:
    parts = stem.split("_")
    for i in range(len(parts) - 1, -1, -1):
        if len(parts[i]) == 14 and parts[i].isdigit():
            return "_".join(parts[:i]), parts[i]
    return stem, ""


@tracked("automation", "코드 복원")
def restore(name: str, version_file: str) -> bool:
    d = dir_of(name) / "versions"
    p = d / Path(version_file).name
    if not p.is_file():
        return False
    tag, _ = _split_version(p.stem)
    m = load(name) or {}
    stage = ""
    if tag != "run":
        stage = next((st for st in (m.get("pipeline") or [])
                      if Path(st).stem == tag), "")
        if not stage:
            return False
    backup_code(name, stage)
    dst = stage_path(name, stage) if stage else (dir_of(name) / "run.py")
    dst.write_text(p.read_text(encoding="utf-8"), encoding="utf-8")
    return True


def code_of(name: str) -> str:
    m = load(name) or {}
    if m.get("pipeline"):
        outs = []
        for st in m["pipeline"]:
            outs.append(f"# ===== 단계 {len(outs) + 1} · {st} =====\n"
                        + stage_code(name, st))
        return "\n\n".join(outs)
    p = dir_of(name) / "run.py"
    try:
        return p.read_text(encoding="utf-8")
    except OSError:
        return ""


@tracked("automation", "자동 작업 삭제")
def remove(name: str) -> bool:
    import shutil
    d = dir_of(name)
    if not d.is_dir():
        return False
    shutil.rmtree(d, ignore_errors=True)
    return True


def record_run(name: str, rec: dict) -> None:
    d = dir_of(name) / "runs"
    d.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%d%H%M%S")
    (d / f"{stamp}.json").write_text(json.dumps(rec, ensure_ascii=False, indent=2),
                                     encoding="utf-8")
    olds = sorted(d.glob("*.json"))
    for p in olds[:-MAX_RUNS]:
        p.unlink(missing_ok=True)


def runs(name: str, limit: int = 20) -> list[dict]:
    d = dir_of(name) / "runs"
    if not d.is_dir():
        return []
    out = []
    for p in sorted(d.glob("*.json"), reverse=True)[:limit]:
        try:
            out.append(json.loads(p.read_text(encoding="utf-8")))
        except Exception:
            continue
    return out


def last_run(name: str) -> dict | None:
    got = runs(name, limit=1)
    return got[0] if got else None
