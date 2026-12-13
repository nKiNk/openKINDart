import shutil
from pathlib import Path

from core import settings_store as ss
from core.runtime import using_home


def _root(home) -> str:
    if home is None:
        return str((ss.load_config() or {}).get("export_dir") or "").strip()
    with using_home(home):
        return str((ss.load_config() or {}).get("export_dir") or "").strip()


def export(work: dict, home=None) -> str:
    root = _root(home)
    base = str(work.get("dir") or "")
    if not root or not base:
        return ""
    src = Path(base).resolve()
    if not src.is_dir():
        return ""
    from server.api.works import files_of
    listed = files_of(work, True, str(work.get("tid") or "")).get("files") or []
    dest = Path(root) / src.name
    copied = 0
    for f in listed:
        rel = str(f.get("rel_path") or "")
        if f.get("kind") != "deliverable" or not rel or rel.startswith("_귀속/"):
            continue
        one = src / rel
        if one.is_symlink() or not one.is_file() or not one.resolve().is_relative_to(src):
            continue
        out = dest / rel
        try:
            out.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(one, out)
            copied += 1
        except OSError:
            continue
    return str(dest) if copied else ""
