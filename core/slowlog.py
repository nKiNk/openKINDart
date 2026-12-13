from __future__ import annotations

import time
from pathlib import Path

LOG_NAME = "slow_requests.log"
SLOW_SECONDS = 1.0
MAX_BYTES = 400_000


def note(what: str, seconds: float, detail: str = "", root=None) -> bool:
    if seconds < SLOW_SECONDS:
        return False
    try:
        from core.config import home
        p = (Path(root) if root is not None else home()) / "logs" / LOG_NAME
        p.parent.mkdir(parents=True, exist_ok=True)
        if p.is_file() and p.stat().st_size > MAX_BYTES:
            data = p.read_bytes()[-MAX_BYTES // 2:]
            p.write_bytes(data[data.find(b"\n") + 1:])
        line = f"{time.strftime('%Y-%m-%dT%H:%M:%S')} {seconds:.2f}s {what}" + (f" · {detail}" if detail else "")
        with p.open("a", encoding="utf-8") as f:
            f.write(line[:600] + "\n")
        return True
    except Exception:
        return False
