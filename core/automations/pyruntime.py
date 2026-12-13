from __future__ import annotations

import hashlib
import json
import os
import platform
import sys
import tarfile
import tempfile
import urllib.request
import zipfile
from pathlib import Path

IMPORT_TO_PKG = {
    "cv2": "opencv-python", "PIL": "pillow", "yaml": "PyYAML",
    "sklearn": "scikit-learn", "dateutil": "python-dateutil",
    "bs4": "beautifulsoup4", "dotenv": "python-dotenv",
    "OpenSSL": "pyopenssl", "Crypto": "pycryptodome",
    "win32com": "pywin32", "fitz": "PyMuPDF", "docx": "python-docx",
    "pptx": "python-pptx", "dns": "dnspython", "serial": "pyserial",
}

FALLBACK_VER = "0.5.24"


def _home() -> Path:
    from core.runtime import home
    return home()


def _target() -> str:
    m = platform.machine().lower()
    if os.name == "nt":
        return "uv-x86_64-pc-windows-msvc.zip"
    if sys.platform == "darwin":
        return ("uv-aarch64-apple-darwin.tar.gz" if m in ("arm64", "aarch64")
                else "uv-x86_64-apple-darwin.tar.gz")
    return ("uv-aarch64-unknown-linux-gnu.tar.gz" if m in ("arm64", "aarch64")
            else "uv-x86_64-unknown-linux-gnu.tar.gz")


def uv_path() -> Path:
    return _home() / "runtime" / ("uv.exe" if os.name == "nt" else "uv")


def _fetch(url: str, timeout: int = 300) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": "kindart"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def _latest_ver(timeout: int = 15) -> str:
    try:
        raw = _fetch("https://api.github.com/repos/astral-sh/uv/releases/latest",
                     timeout=timeout)
        tag = str(json.loads(raw).get("tag_name") or "").strip()
        return tag or FALLBACK_VER
    except Exception:
        return FALLBACK_VER


def ensure_uv(log=None) -> str:
    p = uv_path()
    if p.is_file():
        return str(p)
    def say(t):
        if log:
            log(t)
    try:
        ver = _latest_ver()
        asset = _target()
        base = f"https://github.com/astral-sh/uv/releases/download/{ver}/{asset}"
        say(f"런타임 준비 · uv {ver} 내려받는 중")
        blob = _fetch(base)
        want = _fetch(base + ".sha256", timeout=60).decode("utf-8").split()[0].strip()
        got = hashlib.sha256(blob).hexdigest()
        if want and got != want:
            say("런타임 준비 실패 · 체크섬 불일치")
            return ""
        p.parent.mkdir(parents=True, exist_ok=True)
        name = "uv.exe" if os.name == "nt" else "uv"
        with tempfile.TemporaryDirectory() as td:
            ar = Path(td) / asset
            ar.write_bytes(blob)
            out = Path(td) / "x"
            out.mkdir()
            if asset.endswith(".zip"):
                with zipfile.ZipFile(ar) as z:
                    z.extractall(out)
            else:
                with tarfile.open(ar, "r:gz") as t:
                    t.extractall(out)
            hit = next((f for f in out.rglob(name) if f.is_file()), None)
            if hit is None:
                say("런타임 준비 실패 · 실행파일이 묶음에 없음")
                return ""
            from core import fsatomic
            fsatomic.write_bytes(p, hit.read_bytes())
        if os.name != "nt":
            p.chmod(0o755)
        say("런타임 준비 완료")
        return str(p)
    except Exception as e:
        say(f"런타임 준비 실패 · {type(e).__name__}: {str(e)[:80]}")
        return ""


def packages_for(code: str) -> list[str]:
    from core.automations.argshim import _third_party
    return sorted({IMPORT_TO_PKG.get(m, m) for m in _third_party(code)})


def uv_cmd(uv, script: str, pkgs: list[str]) -> list[str]:
    head = list(uv) if isinstance(uv, (list, tuple)) else [str(uv)]
    cmd = head + ["run", "--no-project"]
    for p in pkgs:
        cmd += ["--with", p]
    return cmd + [str(script)]


def uv_env(base: dict) -> dict:
    r = _home() / "runtime"
    return {**base,
            "UV_CACHE_DIR": str(r / "uv-cache"),
            "UV_PYTHON_INSTALL_DIR": str(r / "pythons")}


def missing_module(stderr: str) -> str:
    for ln in (stderr or "").splitlines():
        if "No module named" in ln:
            name = ln.split("No module named")[-1].strip().strip("'\"").split(".")[0]
            return IMPORT_TO_PKG.get(name, name)
    return ""
