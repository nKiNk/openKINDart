from __future__ import annotations

import os
import subprocess
import sys


def _esc(t: str) -> str:
    return (t or "").replace('"', "'").replace("\\", "/")[:120]


def _cmd(title: str, body: str) -> list[str] | None:
    title, body = _esc(title), _esc(body)
    if sys.platform == "darwin":
        return ["osascript", "-e",
                f'display notification "{body}" with title "{title}"']
    if os.name == "nt":
        ps = (
            "$null=[Windows.UI.Notifications.ToastNotificationManager,"
            "Windows.UI.Notifications,ContentType=WindowsRuntime];"
            "$t=[Windows.UI.Notifications.ToastNotificationManager]::"
            "GetTemplateContent([Windows.UI.Notifications.ToastTemplateType]::ToastText02);"
            "$x=$t.GetElementsByTagName('text');"
            f"$x.Item(0).AppendChild($t.CreateTextNode('{title}'))|Out-Null;"
            f"$x.Item(1).AppendChild($t.CreateTextNode('{body}'))|Out-Null;"
            "[Windows.UI.Notifications.ToastNotificationManager]::"
            "CreateToastNotifier('KINDart').Show("
            "[Windows.UI.Notifications.ToastNotification]::new($t))")
        return ["powershell", "-NoProfile", "-Command", ps]
    if sys.platform.startswith("linux"):
        return ["notify-send", title, body]
    return None


def notify(title: str, body: str = "") -> bool:
    try:
        from core import settings_store as ss
        if (ss.load_config() or {}).get("notify_done") is False:
            return False
    except Exception:
        pass
    c = _cmd(title, body)
    if not c:
        return False
    try:
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
        subprocess.run(c, capture_output=True, timeout=10,
                       stdin=subprocess.DEVNULL, creationflags=flags)
        return True
    except Exception:
        return False
