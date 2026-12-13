import os
from pathlib import Path
import sys


def current():
    from server.version import version
    return {"version": version(), "pid": os.getpid(),
            "executable": str(Path(sys.executable if getattr(sys, "frozen", False) else sys.argv[0]).resolve())}


def record(port):
    import json
    from core.runtime import home
    from core.fsatomic import write_text
    write_text(home() / "runtime_server.json", json.dumps({**current(), "port": port}, ensure_ascii=False))
