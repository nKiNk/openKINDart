from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path
import os

_ROOT = ContextVar("kindart_root", default=None)


def home() -> Path:
    return _ROOT.get() or Path(os.environ.get("KINDART_HOME") or Path.home() / ".kindart")


@contextmanager
def using_home(root):
    token = _ROOT.set(Path(root))
    try:
        yield
    finally:
        _ROOT.reset(token)
