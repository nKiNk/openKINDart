from __future__ import annotations

import itertools
import json
import sys
import threading
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Callable, Mapping, Sequence

from fastapi import Body, HTTPException, Request

SHOW_PATH = "/api/window/show"
API = "/api/window"
DEFAULT_SIZE = (1440, 900)
MIN_SIZE = (480, 360)
_WEBVIEW2_CLIENT = "{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}"

_TEXT = {
    "global.quitConfirmation": "진행 중인 작업이 있습니다. 종료하면 작업이 중단됩니다. 종료할까요?",
    "global.ok": "확인",
    "global.quit": "종료",
    "global.cancel": "취소",
    "global.saveFile": "파일 저장",
    "cocoa.menu.about": "정보",
    "cocoa.menu.services": "서비스",
    "cocoa.menu.view": "보기",
    "cocoa.menu.edit": "편집",
    "cocoa.menu.hide": "가리기",
    "cocoa.menu.hideOthers": "기타 가리기",
    "cocoa.menu.showAll": "모두 보기",
    "cocoa.menu.quit": "종료",
    "cocoa.menu.fullscreen": "전체 화면 시작",
    "cocoa.menu.cut": "오려두기",
    "cocoa.menu.copy": "복사하기",
    "cocoa.menu.paste": "붙여넣기",
    "cocoa.menu.selectAll": "전체 선택",
    "windows.fileFilter.allFiles": "모든 파일",
    "windows.fileFilter.otherFiles": "다른 파일 형식",
}


def display_mode(platform: str, argv: Sequence[str], env: Mapping[str, str],
                 window_available: bool = True) -> str:
    if env.get("KINDART_NO_BROWSER"):
        return "none"
    if window_available and platform in ("win32", "darwin"):
        return "window"
    return "none" if "--background" in argv else "browser"


_WEBVIEW2_CHANNELS = (_WEBVIEW2_CLIENT,
                      "{2CD8A007-E189-409D-A2C8-9AF4EF3C72AA}",
                      "{0D50BFEC-CD6A-4F9A-964C-C7416E3ACB10}",
                      "{65C35B14-6C1D-4122-AC46-7148CC9D6497}")


def _registry_values(path: str, name: str) -> list[str]:
    try:
        import winreg
    except ImportError:
        return []
    found = []
    for root in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
        for view in (winreg.KEY_WOW64_32KEY, winreg.KEY_WOW64_64KEY):
            try:
                with winreg.OpenKey(root, path, 0, winreg.KEY_READ | view) as key:
                    value, _ = winreg.QueryValueEx(key, name)
            except OSError:
                continue
            if value:
                found.append(str(value))
    return found


def _webview2_installed() -> bool:
    return any(v != "0.0.0.0" for key in _WEBVIEW2_CHANNELS
               for v in _registry_values(rf"SOFTWARE\Microsoft\EdgeUpdate\Clients\{key}", "pv"))


def _webview2_folder() -> str:
    import os
    bases = [os.environ.get(k) for k in ("ProgramFiles(x86)", "ProgramFiles", "LOCALAPPDATA")]
    found = []
    for base in filter(None, bases):
        root = Path(base) / "Microsoft" / "EdgeWebView" / "Application"
        try:
            found += [p.parent for p in root.glob("*/msedgewebview2.exe")]
        except OSError:
            continue

    def version(p):
        try:
            return tuple(int(x) for x in p.name.split("."))
        except ValueError:
            return ()
    found = [p for p in found if version(p)]
    return str(max(found, key=version)) if found else ""


def unavailable_reason() -> str:
    try:
        import webview
    except Exception as exc:
        return f"창 라이브러리를 불러오지 못했습니다: {exc!r}"
    if sys.platform == "win32" and not _webview2_installed():
        folder = _webview2_folder()
        if not folder:
            return "WebView2 런타임이 설치되어 있지 않습니다."
        webview.settings["WEBVIEW2_RUNTIME_PATH"] = folder
    return ""


def edge_path() -> str:
    if sys.platform != "win32":
        return ""
    import os
    for value in _registry_values(r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\msedge.exe", ""):
        if Path(value.strip('"')).is_file():
            return value.strip('"')
    for base in filter(None, (os.environ.get(k) for k in ("ProgramFiles(x86)", "ProgramFiles", "LOCALAPPDATA"))):
        exe = Path(base) / "Microsoft" / "Edge" / "Application" / "msedge.exe"
        if exe.is_file():
            return str(exe)
    return ""


def open_page(url: str) -> bool:
    exe = edge_path()
    if exe:
        try:
            import subprocess
            flags = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
            subprocess.Popen([exe, f"--app={url}"], creationflags=flags, close_fds=True,
                             stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return True
        except OSError:
            pass
    import webbrowser
    return bool(webbrowser.open(url))


def show_running(base: str) -> bool:
    req = urllib.request.Request(base + SHOW_PATH, data=b"{}", method="POST",
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=3) as r:
            return bool(json.loads(r.read().decode("utf-8")).get("ok"))
    except Exception:
        return False


def is_work_window(wid: str) -> bool:
    return not wid.startswith("s")


def window_url(base: str, wid: str, view: str = "", tid: str = "") -> str:
    query = {"win": wid}
    if view:
        query["p"] = view
    if tid:
        query["tid"] = tid
    return base.rstrip("/") + "/?" + urllib.parse.urlencode(query)


def visible(geom: Mapping | None, screens: Sequence) -> bool:
    if not geom or geom.get("x") is None or geom.get("y") is None:
        return False
    x, y = int(geom["x"]), int(geom["y"])
    return any(s.x <= x and x + 80 <= s.x + s.width and s.y <= y and y + 40 <= s.y + s.height for s in screens)


def split_place(parent: Mapping | None, screens: Sequence) -> dict:
    if not screens:
        return {"width": DEFAULT_SIZE[0], "height": DEFAULT_SIZE[1]}

    def holds(s, point):
        return s.x <= point[0] < s.x + s.width and s.y <= point[1] < s.y + s.height

    center = None
    if parent and parent.get("x") is not None:
        center = (int(parent["x"]) + int(parent.get("width") or 0) // 2, int(parent["y"]) + int(parent.get("height") or 0) // 2)
    if len(screens) > 1:
        home = next((s for s in screens if center and holds(s, center)), screens[0])
        other = next(s for s in screens if s is not home)
        return {"x": other.x + 40, "y": other.y + 40,
                "width": max(MIN_SIZE[0], other.width - 80), "height": max(MIN_SIZE[1], other.height - 120)}
    s = screens[0]
    return {"x": s.x + s.width // 2, "y": s.y + 40,
            "width": max(MIN_SIZE[0], s.width // 2 - 20), "height": max(MIN_SIZE[1], s.height - 120)}


TASKBAR = 48


class _Area:
    def __init__(self, x, y, width, height):
        self.x, self.y, self.width, self.height = int(x), int(y), int(width), int(height)


def system_scale() -> float:
    if sys.platform != "win32":
        return 1.0
    try:
        import ctypes
        dpi = ctypes.windll.user32.GetDpiForSystem()
        return dpi / 96 if dpi else 1.0
    except Exception:
        return 1.0


def logical_screens(screens: Sequence, scale: float) -> list:
    if not scale or abs(scale - 1.0) < 1e-6:
        return list(screens)
    return [_Area(round(s.x / scale), round(s.y / scale), s.width / scale, s.height / scale) for s in screens]


def fit_inside(geom: Mapping, screens: Sequence) -> dict:
    g = dict(geom)
    if not screens:
        return g
    x, y = g.get("x"), g.get("y")
    home = next((s for s in screens if x is not None and y is not None
                 and s.x <= x < s.x + s.width and s.y <= y < s.y + s.height), screens[0])
    room_w, room_h = home.width, max(MIN_SIZE[1], home.height - TASKBAR)
    width = max(MIN_SIZE[0], min(int(g.get("width") or DEFAULT_SIZE[0]), room_w))
    height = max(MIN_SIZE[1], min(int(g.get("height") or DEFAULT_SIZE[1]), room_h))
    if x is None or y is None:
        x, y = home.x + (home.width - width) // 2, home.y + (room_h - height) // 2
    g.update(x=min(max(int(x), home.x), home.x + home.width - width),
             y=min(max(int(y), home.y), home.y + room_h - height), width=width, height=height)
    return g


class WindowError(Exception):
    pass


class AppWindow:

    def __init__(self, url: str, storage: Path, busy: Callable[[], bool],
                 on_loaded: Callable[[], None] | None = None, layout: Path | None = None):
        self._url = url.rstrip("/")
        self._storage = storage
        self._busy = busy
        self._on_loaded = on_loaded
        self._layout = layout
        self._windows: dict[str, object] = {}
        self._live: dict[str, dict] = {}
        self._views: dict[str, dict] = {}
        self._titles: dict[str, str] = {}
        self._opening: set[str] = set()
        self._forced = False
        self._lock = threading.RLock()

    def _saved(self) -> dict:
        try:
            return json.loads(self._layout.read_text(encoding="utf-8")) if self._layout else {}
        except (OSError, ValueError):
            return {}

    def _remember(self, wid: str) -> None:
        g = self._live.get(wid)
        if not self._layout or not g or g.get("x") is None:
            return
        data = self._saved()
        data[wid] = {k: g[k] for k in ("x", "y", "width", "height", "maximized") if g.get(k) is not None}
        try:
            self._layout.parent.mkdir(parents=True, exist_ok=True)
            self._layout.write_text(json.dumps(data), encoding="utf-8")
        except OSError:
            pass

    def _track(self, wid: str, **change) -> None:
        with self._lock:
            g = self._live.get(wid)
            if g is None:
                return
            if "maximized" in change:
                g["maximized"] = change["maximized"]
                return
            if g.get("maximized") or change.get("x", 0) < -10000 or change.get("y", 0) < -10000:
                return
            g.update(change)

    def _open(self, wid: str, url: str, title: str, place: Mapping | None = None, screens: Sequence = ()) -> object:
        import webview
        saved = self._saved().get(wid)
        g = dict(saved) if wid != "1" and visible(saved, screens) else dict(place or {})
        if wid != "1" and screens:
            g = fit_inside(g, screens)
        kwargs = dict(width=int(g.get("width") or DEFAULT_SIZE[0]), height=int(g.get("height") or DEFAULT_SIZE[1]),
                      min_size=MIN_SIZE, text_select=True, localization=_TEXT)
        if g.get("x") is not None:
            kwargs.update(x=int(g["x"]), y=int(g["y"]))
        if g.get("maximized"):
            kwargs["maximized"] = True
        window = webview.create_window(title, url, **kwargs)
        with self._lock:
            self._windows[wid] = window
            self._titles[wid] = title
            self._live[wid] = {"x": kwargs.get("x"), "y": kwargs.get("y"), "width": kwargs["width"],
                               "height": kwargs["height"], "maximized": bool(kwargs.get("maximized"))}
            self._opening.discard(wid)
        events = window.events
        events.closing += lambda: self._closing(wid)
        if hasattr(events, "closed"):
            events.closed += lambda: self._closed(wid)
        events.loaded += self._loaded
        for name, handler in (("moved", lambda x, y: self._track(wid, x=x, y=y)),
                              ("resized", lambda width, height: self._track(wid, width=width, height=height)),
                              ("maximized", lambda: self._track(wid, maximized=True)),
                              ("restored", lambda: self._track(wid, maximized=False))):
            event = getattr(events, name, None)
            if event is not None:
                event += handler
        return window

    def run(self) -> None:
        import webview
        webview.settings["ALLOW_DOWNLOADS"] = True
        allow_edit_menu()
        with self._lock:
            if self._forced:
                return
        self._open("1", self._url, "KINDart")
        webview.start(private_mode=False, storage_path=str(self._storage))

    def _screens(self) -> list:
        try:
            import webview
            found = webview.screens
            try:
                screens = list(found)
            except TypeError:
                screens = list(found())
            return logical_screens(screens, system_scale())
        except Exception:
            return []

    def _reserve(self) -> str:
        with self._lock:
            if self._forced or not self._windows:
                raise WindowError("창이 닫히는 중입니다.")
            wid = next(str(n) for n in itertools.count(1) if str(n) not in self._windows and str(n) not in self._opening)
            self._opening.add(wid)
            return wid

    def open_work(self, origin: str) -> str:
        wid = self._reserve()
        ref = self._position(origin)
        place = {"x": ref["x"] + 40, "y": ref["y"] + 40, "width": ref["width"], "height": ref["height"]} if ref else None
        try:
            self._open(wid, window_url(self._url, wid), f"KINDart ({wid})", place, self._screens())
        except Exception:
            with self._lock:
                self._opening.discard(wid)
            raise
        return wid

    def _position(self, wid: str) -> dict | None:
        window = self._windows.get(wid)
        if window is None:
            return None
        try:
            return {"x": int(window.x), "y": int(window.y), "width": int(window.width), "height": int(window.height)}
        except Exception:
            g = self._live.get(wid) or {}
            return g if g.get("x") is not None else None

    def split(self, origin: str, view: str, tid: str, title: str = "") -> str:
        if not is_work_window(origin) or origin not in self._windows:
            raise WindowError("분할할 작업창이 없습니다.")
        sid = "s" + origin
        with self._lock:
            self._views[origin] = {"view": view, "tid": tid}
            existing = self._windows.get(sid)
            if existing is None:
                if self._forced or sid in self._opening:
                    raise WindowError("창이 닫히는 중입니다.")
                self._opening.add(sid)
        if existing is not None:
            existing.restore()
            existing.show()
            return sid
        name = self._split_title(title)
        try:
            self._open(sid, window_url(self._url, sid, view, tid), name, split_place(self._position(origin), self._screens()),
                       self._screens())
        except Exception:
            with self._lock:
                self._opening.discard(sid)
            raise
        return sid

    @staticmethod
    def _split_title(title: str) -> str:
        title = " ".join(str(title or "").split())[:80]
        return f"KINDart · {title}" if title else "KINDart"

    def unsplit(self, origin: str) -> bool:
        window = self._windows.get("s" + origin)
        if window is None:
            return False
        window.destroy()
        return True

    def sync(self, wid: str, view: str = "", tid: str = "", title: str = "") -> dict:
        rename = None
        with self._lock:
            out = {"ok": True, "known": wid in self._windows,
                   "windows": sum(1 for w in self._windows if is_work_window(w)), "all": len(self._windows)}
            if is_work_window(wid):
                self._views[wid] = {"view": view, "tid": tid}
                out["split"] = ("s" + wid) in self._windows or ("s" + wid) in self._opening
            else:
                parent = self._views.get(wid[1:]) or {}
                out["follow"] = parent if parent.get("view") and parent.get("tid") else None
                name = self._split_title(title)
                if title and wid in self._windows and self._titles.get(wid) != name:
                    self._titles[wid] = name
                    rename = self._windows[wid]
        if rename is not None:
            try:
                rename.set_title(name)
            except Exception:
                pass
        return out

    def _loaded(self):
        callback, self._on_loaded = self._on_loaded, None
        if callback:
            try:
                callback()
            except Exception:
                pass

    def _closing(self, wid: str):
        with self._lock:
            window = self._windows.get(wid)
            last = is_work_window(wid) and not any(is_work_window(o) for o in self._windows if o != wid)
        if window is not None:
            window.confirm_close = (not self._forced) and last and self._busy()

    def _closed(self, wid: str):
        with self._lock:
            self._remember(wid)
            self._windows.pop(wid, None)
            self._live.pop(wid, None)
            self._titles.pop(wid, None)
            split = self._windows.get("s" + wid) if is_work_window(wid) else None
            if is_work_window(wid):
                self._views.pop(wid, None)
        if split is not None:
            try:
                split.destroy()
            except Exception:
                pass

    def show(self) -> bool:
        with self._lock:
            works = sorted((w for w in self._windows if is_work_window(w)), key=int)
            window = None if self._forced or not works else self._windows[works[0]]
        if window is None:
            return False
        window.restore()
        window.show()
        return True

    def close(self) -> None:
        with self._lock:
            self._forced = True
            windows = list(self._windows.values())
        for window in windows:
            try:
                window.destroy()
            except Exception:
                pass


def add_routes(app, window: AppWindow | None, doc_stamp: Callable[[str], str] | None = None) -> None:
    def need(request: Request) -> AppWindow:
        origin = request.headers.get("origin")
        if origin and urllib.parse.urlsplit(origin).netloc != request.url.netloc:
            raise HTTPException(403, "KINDart 화면에서만 창을 열 수 있습니다.")
        if window is None:
            raise HTTPException(409, "창 없이 실행 중입니다.")
        return window

    def wid_of(payload: dict) -> str:
        wid = str((payload or {}).get("win") or "1")
        if not (wid.isdigit() or (wid.startswith("s") and wid[1:].isdigit())):
            raise HTTPException(400, "창 번호가 잘못되었습니다.")
        return wid

    def show_window():
        if not (window and window.show()):
            raise HTTPException(409, "창 없이 실행 중입니다.")
        return {"ok": True}

    def sync(request: Request, payload: dict = Body(default={})):
        w, wid = need(request), wid_of(payload)
        view = str(payload.get("view") or "")
        tid = str(payload.get("tid") or "")
        out = w.sync(wid, view if view in ("works", "research") else "", tid, str(payload.get("title") or ""))
        if doc_stamp and view == "works" and tid:
            try:
                out["stamp"] = doc_stamp(tid)
            except Exception:
                out["stamp"] = ""
        return out

    def new_window(request: Request, payload: dict = Body(default={})):
        try:
            return {"ok": True, "win": need(request).open_work(wid_of(payload))}
        except WindowError as e:
            raise HTTPException(409, str(e))

    def split(request: Request, payload: dict = Body(default={})):
        w, wid = need(request), wid_of(payload)
        view, tid = str(payload.get("view") or ""), str(payload.get("tid") or "")
        if view not in ("works", "research") or not tid:
            raise HTTPException(400, "분할할 작업이 없습니다.")
        try:
            return {"ok": True, "win": w.split(wid, view, tid, str(payload.get("title") or ""))}
        except WindowError as e:
            raise HTTPException(409, str(e))

    def unsplit(request: Request, payload: dict = Body(default={})):
        return {"ok": need(request).unsplit(wid_of(payload))}

    def notify(request: Request, payload: dict = Body(default={})):
        need(request)
        from core import os_notify
        return {"ok": True, "shown": os_notify.alert(str(payload.get("title") or ""), str(payload.get("body") or ""))}

    app.add_api_route(SHOW_PATH, show_window, methods=["POST"])
    app.add_api_route(API + "/notify", notify, methods=["POST"])
    app.add_api_route(API + "/sync", sync, methods=["POST"])
    app.add_api_route(API + "/new", new_window, methods=["POST"])
    app.add_api_route(API + "/split", split, methods=["POST"])
    app.add_api_route(API + "/unsplit", unsplit, methods=["POST"])


EDIT_MENU_NAMES = frozenset({"copy", "cut", "paste", "pasteAsPlainText", "selectAll", "undo", "redo",
                             "copyLinkLocation", "copyImage", "copyImageLocation", "emoji"})
_MAC_KEEP_WORDS = ("Copy", "Cut", "Paste", "SelectAll", "Undo", "Redo")
_MAC_KEEP_ACTIONS = frozenset({"cut:", "copy:", "paste:", "pasteAsPlainText:", "selectAll:", "undo:", "redo:"})


def keep_edit_items(items, keep, separator) -> list:
    out = []
    for item in items:
        if separator(item):
            if out and not separator(out[-1]):
                out.append(item)
        elif keep(item):
            out.append(item)
    while out and separator(out[-1]):
        out.pop()
    return out


def _mac_keep(item) -> bool:
    ident = str(item.identifier() or "")
    action = item.action()
    name = action.decode() if isinstance(action, bytes) else str(action or "")
    return name in _MAC_KEEP_ACTIONS or any(w in ident for w in _MAC_KEEP_WORDS)


def allow_edit_menu() -> None:
    try:
        if sys.platform == "darwin":
            _mac_edit_menu()
        elif sys.platform == "win32":
            _windows_edit_menu()
    except Exception:
        pass


def _mac_edit_menu() -> None:
    import objc
    from webview.platforms import cocoa
    host = cocoa.BrowserView.WebKitHost
    if getattr(host, "_kindart_edit_menu", False):
        return

    def willOpenMenu_withEvent_(self, menu, event):
        items = list(menu.itemArray())
        kept = keep_edit_items(items, _mac_keep, lambda i: bool(i.isSeparatorItem()))
        for item in items:
            if item not in kept:
                menu.removeItem_(item)
    objc.classAddMethods(host, [objc.selector(willOpenMenu_withEvent_, selector=b"willOpenMenu:withEvent:",
                                              signature=b"v@:@@")])
    host._kindart_edit_menu = True


def _windows_edit_menu() -> None:
    from webview.platforms import edgechromium
    chrome = edgechromium.EdgeChrome
    if getattr(chrome, "_kindart_edit_menu", False):
        return
    original = chrome.on_webview_ready

    def trim(sender, args):
        items = args.MenuItems
        listed = [items[i] for i in range(items.Count)]
        kept = keep_edit_items(listed, lambda i: str(i.Name) in EDIT_MENU_NAMES,
                               lambda i: str(i.Kind) == "Separator")
        for i in range(items.Count - 1, -1, -1):
            if items[i] not in kept:
                items.RemoveAt(i)
        if not kept:
            args.Handled = True

    def on_webview_ready(self, sender, args):
        original(self, sender, args)
        if args.IsSuccess:
            sender.CoreWebView2.Settings.AreDefaultContextMenusEnabled = True
            sender.CoreWebView2.ContextMenuRequested += trim
    chrome.on_webview_ready = on_webview_ready
    chrome._kindart_edit_menu = True

