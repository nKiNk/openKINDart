import os
import shutil
import string
import sys
from pathlib import Path

from core import settings_store as ss

FOLDER = "KINDart"


def _frozen() -> bool:
    return bool(getattr(sys, "frozen", False))


def _mac() -> bool:
    return sys.platform == "darwin"


def moves_program() -> bool:
    return _frozen() and not _mac()


def default_parent() -> str:
    if os.name == "nt":
        return (os.environ.get("SystemDrive") or "C:") + "\\"
    return str(Path.home())


def _has_works() -> bool:
    try:
        return any((ss.home() / "data" / "works").glob("*.json"))
    except OSError:
        return False


def needed() -> bool:
    asked = str(os.environ.get("KINDART_INSTALL_CHOICE") or "").strip() not in ("", "0")
    if not (_frozen() or asked):
        return False
    if (ss.load_config() or {}).get("install_dir"):
        return False
    return not _has_works()


def state() -> dict:
    parent = default_parent()
    return {"needed": needed(), "parent": parent, "target": str(Path(parent) / FOLDER),
            "folder": FOLDER, "program": moves_program()}


def roots() -> list[str]:
    if os.name == "nt":
        return [f"{c}:\\" for c in string.ascii_uppercase if os.path.isdir(f"{c}:\\")]
    return ["/"]


def browse(path: str = "") -> dict:
    p = Path(path).expanduser() if str(path or "").strip() else Path(default_parent())
    if not p.is_absolute() or not p.is_dir():
        raise ValueError("폴더를 찾을 수 없습니다.")
    p = p.resolve()
    names = []
    try:
        with os.scandir(p) as it:
            for e in it:
                if e.name.startswith((".", "$")):
                    continue
                try:
                    if e.is_dir():
                        names.append(e.name)
                except OSError:
                    continue
    except OSError as exc:
        raise ValueError("폴더를 열 수 없습니다.") from exc
    names.sort(key=str.lower)
    up = "" if p.parent == p else str(p.parent)
    return {"path": str(p), "up": up, "dirs": names[:500], "roots": roots(),
            "target": str(p / FOLDER)}


def _probe(folder: Path) -> None:
    probe = folder / ".kindart-write-test"
    try:
        probe.write_text("ok", encoding="utf-8")
        probe.unlink()
    except OSError as exc:
        raise ValueError("이 폴더에는 저장할 수 없습니다. 다른 폴더를 고르세요.") from exc


def _copy_program(target: Path) -> str:
    src = Path(sys.executable).resolve()
    dst = target / src.name
    if dst.resolve() == src:
        return ""
    try:
        shutil.copy2(src, dst)
        side = src.with_name("KINDart-start.cmd")
        if side.is_file():
            shutil.copy2(side, target / side.name)
    except OSError as exc:
        raise ValueError("실행파일을 복사하지 못했습니다. 다른 폴더를 고르세요.") from exc
    return str(dst)


def apply(parent: str) -> dict:
    raw = str(parent or "").strip()
    if not raw:
        raise ValueError("폴더를 고르세요.")
    base = Path(raw).expanduser()
    if not base.is_absolute() or not base.is_dir():
        raise ValueError("폴더를 찾을 수 없습니다.")
    target = base.resolve() / FOLDER
    try:
        target.mkdir(exist_ok=True)
    except OSError as exc:
        raise ValueError("이 폴더에는 저장할 수 없습니다. 다른 폴더를 고르세요.") from exc
    _probe(target)
    workspace = target / "workspace"
    results = target / "research"
    try:
        workspace.mkdir(exist_ok=True)
        results.mkdir(exist_ok=True)
    except OSError as exc:
        raise ValueError("이 폴더에는 저장할 수 없습니다. 다른 폴더를 고르세요.") from exc
    program = _copy_program(target) if moves_program() else ""
    ss.save_config({"workspace": str(workspace), "install_dir": str(target),
                    "export_dir": str(results)})
    return {"target": str(target), "workspace": str(workspace), "results": str(results),
            "program": program}
