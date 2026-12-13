from __future__ import annotations

import os
import subprocess
import sys
import threading
import time
from xml.sax.saxutils import escape

APP_ID = "KINDart"
_recent: dict[str, float] = {}
_lock = threading.Lock()


def _fresh(key: str, within: float = 10.0) -> bool:
    now = time.monotonic()
    with _lock:
        for k in [k for k, t in _recent.items() if now - t > within]:
            _recent.pop(k, None)
        if key in _recent:
            return False
        _recent[key] = now
        return True


def toast_xml(title: str, body: str) -> str:
    return ('<toast><visual><binding template="ToastGeneric">'
            f'<text>{escape(title)}</text><text>{escape(body)}</text>'
            '</binding></visual></toast>')


_PS_TOAST = ("[Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime] | Out-Null;"
             "[Windows.Data.Xml.Dom.XmlDocument, Windows.Data.Xml.Dom.XmlDocument, ContentType = WindowsRuntime] | Out-Null;"
             "$x = New-Object Windows.Data.Xml.Dom.XmlDocument; $x.LoadXml($env:KINDART_TOAST_XML);"
             "$t = New-Object Windows.UI.Notifications.ToastNotification $x;"
             "[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier($env:KINDART_TOAST_APP).Show($t)")

_MAC_NOTE = ["-e", "on run argv", "-e", "display notification (item 2 of argv) with title (item 1 of argv)", "-e", "end run"]


def _win_register_app() -> None:
    import winreg
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, "Software\\Classes\\AppUserModelId\\" + APP_ID) as key:
        winreg.SetValueEx(key, "DisplayName", 0, winreg.REG_SZ, APP_ID)


def _win_toast(title: str, body: str) -> None:
    _win_register_app()
    exe = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32", "WindowsPowerShell", "v1.0", "powershell.exe")
    env = {k: v for k, v in os.environ.items() if k.upper() != "PSMODULEPATH"}
    env.update(KINDART_TOAST_XML=toast_xml(title, body), KINDART_TOAST_APP=APP_ID)
    subprocess.run([exe, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command", _PS_TOAST],
                   env=env, timeout=20, capture_output=True, creationflags=0x08000000)


def _win_windows() -> list:
    import ctypes
    from ctypes import wintypes
    user32 = ctypes.windll.user32
    pid, found = os.getpid(), []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def each(hwnd, _):
        owner = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(owner))
        if owner.value == pid and user32.IsWindowVisible(hwnd) and user32.GetWindowTextLengthW(hwnd) > 0:
            found.append(hwnd)
        return True
    user32.EnumWindows(each, 0)
    return found


def _win_active() -> bool:
    import ctypes
    from ctypes import wintypes
    user32 = ctypes.windll.user32
    owner = wintypes.DWORD()
    user32.GetWindowThreadProcessId(user32.GetForegroundWindow(), ctypes.byref(owner))
    return owner.value == os.getpid()


def _win_flash() -> None:
    import ctypes
    from ctypes import wintypes

    class FLASHWINFO(ctypes.Structure):
        _fields_ = [("cbSize", wintypes.UINT), ("hwnd", wintypes.HWND), ("dwFlags", wintypes.DWORD),
                    ("uCount", wintypes.UINT), ("dwTimeout", wintypes.DWORD)]
    for hwnd in _win_windows():
        info = FLASHWINFO(ctypes.sizeof(FLASHWINFO), hwnd, 0x3 | 0xC, 0, 0)
        ctypes.windll.user32.FlashWindowEx(ctypes.byref(info))


def _mac_active() -> bool:
    from AppKit import NSApplication
    return bool(NSApplication.sharedApplication().isActive())


def _mac_note(title: str, body: str) -> None:
    subprocess.run(["/usr/bin/osascript", *_MAC_NOTE, title, body], timeout=20, capture_output=True)


def _mac_bounce() -> None:
    from AppKit import NSApplication
    from PyObjCTools import AppHelper
    AppHelper.callAfter(lambda: NSApplication.sharedApplication().requestUserAttention_(0))


def _quiet(fn, *args) -> None:
    try:
        fn(*args)
    except Exception:
        pass


def alert(title: str, body: str = "") -> bool:
    title, body = str(title or "KINDart")[:80], str(body or "")[:160]
    if not _fresh(title + "\n" + body):
        return True
    try:
        if sys.platform == "win32":
            if _win_active():
                return False
            _quiet(_win_flash)
            threading.Thread(target=_quiet, args=(_win_toast, title, body), daemon=True).start()
            return True
        if sys.platform == "darwin":
            if _mac_active():
                return False
            _quiet(_mac_bounce)
            threading.Thread(target=_quiet, args=(_mac_note, title, body), daemon=True).start()
            return True
    except Exception:
        return False
    return False
