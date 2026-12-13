from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEV = "개발본"


def version() -> str:
    for p in (ROOT / "data" / "VERSION",):
        try:
            if p.is_file():
                v = p.read_text(encoding="utf-8").strip()
                if v:
                    return v
        except Exception:
            pass
    return DEV


def is_release() -> bool:
    return version() != DEV


def _num(v: str) -> tuple:
    import re
    m = re.findall(r"\d+", str(v or ""))
    return tuple(int(x) for x in m[:4]) or (0,)


def newer(remote: str, local: str) -> bool:
    if not remote or local == DEV:
        return False
    return _num(remote) > _num(local)
