from __future__ import annotations

import os
import plistlib
import subprocess
import sys
from pathlib import Path

APP_NAME = "KINDart"
BACKGROUND_ARG = "--background"
MAC_LABEL = "com.kindart.app"
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"


def executable() -> str:
    return sys.executable if getattr(sys, "frozen", False) else ""


def _platform() -> str:
    return "win" if os.name == "nt" else ("mac" if sys.platform == "darwin" else "linux")


def _mac_bundle(exe: str) -> Path | None:
    p = Path(exe)
    for parent in p.parents:
        if parent.suffix == ".app":
            return parent
    return None


def _mac_plist() -> Path:
    return Path.home() / "Library" / "LaunchAgents" / f"{MAC_LABEL}.plist"


def _linux_autostart() -> Path:
    return Path.home() / ".config" / "autostart" / "kindart.desktop"


def _desktop_entry(exe: str, background: bool) -> str:
    args = f'"{exe}"' + (f" {BACKGROUND_ARG}" if background else "")
    return ("[Desktop Entry]\nType=Application\nName=KINDart\n"
            f"Exec={args}\nTerminal=false\n")


def autostart_enabled() -> bool:
    plat = _platform()
    if plat == "win":
        try:
            import winreg
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as k:
                winreg.QueryValueEx(k, APP_NAME)
            return True
        except OSError:
            return False
    if plat == "mac":
        return _mac_plist().is_file()
    return _linux_autostart().is_file()


def set_autostart(on: bool) -> dict:
    exe = executable()
    if on and not exe:
        raise ValueError("자동 실행은 설치한 실행파일에서만 켤 수 있습니다.")
    plat = _platform()
    if plat == "win":
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as k:
            if on:
                winreg.SetValueEx(k, APP_NAME, 0, winreg.REG_SZ, f'"{exe}" {BACKGROUND_ARG}')
            else:
                try:
                    winreg.DeleteValue(k, APP_NAME)
                except FileNotFoundError:
                    pass
    elif plat == "mac":
        path = _mac_plist()
        if on:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(plistlib.dumps({"Label": MAC_LABEL,
                                             "ProgramArguments": [exe, BACKGROUND_ARG],
                                             "RunAtLoad": True, "ProcessType": "Interactive"}))
        else:
            path.unlink(missing_ok=True)
    else:
        path = _linux_autostart()
        if on:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(_desktop_entry(exe, background=True), encoding="utf-8")
        else:
            path.unlink(missing_ok=True)
    return {"ok": True, "autostart": autostart_enabled()}


_WIN_SHORTCUT_PS = (
    "$w = New-Object -ComObject WScript.Shell; "
    "foreach ($d in @([Environment]::GetFolderPath('Desktop'), [Environment]::GetFolderPath('Programs'))) { "
    "$p = Join-Path $d 'KINDart.lnk'; $s = $w.CreateShortcut($p); "
    "$s.TargetPath = $env:KD_EXE; $s.WorkingDirectory = $env:KD_DIR; "
    "$s.IconLocation = $env:KD_EXE + ',0'; $s.Description = 'KINDart 열기'; $s.Save(); "
    "Write-Output $p }")


def create_shortcuts() -> dict:
    exe = executable()
    if not exe:
        raise ValueError("바로가기는 설치한 실행파일에서만 만들 수 있습니다.")
    plat = _platform()
    made: list[str] = []
    if plat == "win":
        env = {**os.environ, "KD_EXE": exe, "KD_DIR": str(Path(exe).parent)}
        r = subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", _WIN_SHORTCUT_PS],
                           capture_output=True, text=True, timeout=30, env=env)
        if r.returncode != 0:
            raise RuntimeError("바로가기를 만들지 못했습니다: " + (r.stderr or r.stdout).strip()[:200])
        made = [ln.strip() for ln in r.stdout.splitlines() if ln.strip()]
    elif plat == "mac":
        target = _mac_bundle(exe) or Path(exe)
        link = Path.home() / "Desktop" / ("KINDart.app" if target.suffix == ".app" else "KINDart")
        if link.is_symlink() or link.exists():
            if not link.is_symlink():
                raise ValueError(f"바탕화면에 같은 이름의 파일이 이미 있습니다: {link}")
            link.unlink()
        link.symlink_to(target)
        made = [str(link)]
    else:
        apps = Path.home() / ".local" / "share" / "applications" / "kindart.desktop"
        apps.parent.mkdir(parents=True, exist_ok=True)
        apps.write_text(_desktop_entry(exe, background=False), encoding="utf-8")
        made = [str(apps)]
        desk = Path.home() / "Desktop"
        if desk.is_dir():
            (desk / "kindart.desktop").write_text(_desktop_entry(exe, background=False), encoding="utf-8")
            made.append(str(desk / "kindart.desktop"))
    return {"ok": True, "made": made}


def state() -> dict:
    from core.runtime_identity import current
    return {"platform": _platform(), "installed": bool(executable()),
            "autostart": autostart_enabled(), **current()}
