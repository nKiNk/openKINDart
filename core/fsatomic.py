from __future__ import annotations

import os
import time
import uuid
from pathlib import Path


def write_bytes(p: Path, data: bytes, mode: int | None = None) -> None:
    p = Path(p)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.parent / f".{p.name}.{uuid.uuid4().hex[:8]}.tmp"
    import stat
    permissions = mode if mode is not None else (stat.S_IMODE(p.stat().st_mode) if p.exists() else 0o666)
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, permissions)
    with os.fdopen(fd, "wb") as out:
        out.write(data)
        out.flush()
        os.fsync(out.fileno())
    for i in range(20):
        try:
            os.replace(tmp, p)
            return
        except PermissionError:
            time.sleep(0.05)
    raise PermissionError(f"원자 교체 실패: {p}; 저장할 새 판: {tmp}")


def write_text(p: Path, text: str, encoding: str = "utf-8") -> None:
    write_bytes(p, text.encode(encoding))


def read_bytes(p: Path) -> bytes:
    p = Path(p)
    for _ in range(20):
        try:
            return p.read_bytes()
        except PermissionError:
            time.sleep(0.05)
    return p.read_bytes()
