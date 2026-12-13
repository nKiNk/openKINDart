from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from fastapi import FastAPI  # noqa: E402

from core.config import Settings  # noqa: E402


def _core_status() -> dict:
    out = {}
    for name, mod in (("codec", "core.codec.dsd_codec"),
                      ("revision", "core.revision.dsd_revision"),
                      ("locator", "core.revision.dsd_locator"),
                      ("backdata", "core.backdata.impact"),
                      ("form", "core.codec.dsd_form"),
                      ("ksd", "core.codec.ksd_codec")):
        try:
            __import__(mod)
            out[name] = True
        except Exception:
            out[name] = False
    return out


from contextlib import asynccontextmanager


@asynccontextmanager
async def lifespan(app):
    from core import execution
    from core.runtime import home, using_home
    from server import schedule
    from core import settings_store
    from server.api.works import sweep_orphans
    root = home()
    with using_home(root):
        execution.recover(root)
        sweep_orphans()
        schedule.start(settings_store.agent_env)
        _start_exchange_take(root)
        from server import work_collaboration
        link_stop = work_collaboration.start(app)
        try:
            yield
        finally:
            link_stop()
            schedule.stop()
            execution.shutdown(root)


def _start_exchange_take(root) -> None:
    import os
    if any(str(os.environ.get(k) or "").strip() not in ("", "0")
           for k in ("KINDART_NO_AUTOSETUP", "KINDART_NO_BOOTSTRAP")):
        return
    import threading
    import time

    def run():
        from core.runtime import using_home
        with using_home(root):
            try:
                from server import bootstrap
                bootstrap.resume_held()
            except Exception:
                pass
        time.sleep(15)
        with using_home(root):
            try:
                from server import bootstrap
                bootstrap.retry_missing()
            except Exception:
                pass
        while True:
            with using_home(root):
                try:
                    from server.api import contrib
                    contrib.auto_take_exchange()
                except Exception:
                    pass
            time.sleep(6 * 3600)
    threading.Thread(target=run, daemon=True, name="kindart-exchange-take").start()


_PORT_NOTED: dict = {}


def note_runtime_port(request) -> None:
    try:
        if (request.client and request.client.host == "testclient") or \
                (request.scope.get("server") or ("", 0))[0] == "testserver":
            return
        port = request.url.port or (request.scope.get("server") or (None, None))[1]
        if not port or _PORT_NOTED.get("port") == port:
            return
        from core.config import home as _home
        d = _home()
        d.mkdir(parents=True, exist_ok=True)
        (d / "runtime_port.txt").write_text(str(port), encoding="utf-8")
        from core.runtime_identity import record
        record(port)
        _PORT_NOTED["port"] = port
    except Exception:
        pass


def create_app() -> FastAPI:
    settings = Settings.load()
    app = FastAPI(title="kindart", docs_url="/api/docs", lifespan=lifespan)
    app.state.settings = settings
    from fastapi.staticfiles import StaticFiles

    class _NoCacheStatic(StaticFiles):
        def file_response(self, *a, **k):
            resp = super().file_response(*a, **k)
            resp.headers["Cache-Control"] = "no-cache"
            return resp

    app.mount("/static", _NoCacheStatic(directory=Path(__file__).parent / "ui" / "static"), name="static")

    from fastapi.responses import JSONResponse

    from core.execution import BusyError

    @app.exception_handler(BusyError)
    async def _busy(request, exc):
        return JSONResponse(status_code=409, content={"detail": str(exc)})

    @app.exception_handler(Exception)
    async def _unhandled(request, exc):
        return JSONResponse(status_code=500,
                            content={"detail": f"{type(exc).__name__}: {exc}"[:300]})

    @app.get("/health")
    def health():
        from core.runtime_identity import current
        return {"ok": True, "app": "kindart", **current()}

    @app.get("/api/status")
    def status():
        cur = getattr(app.state, "settings", None) or settings
        return {"ok": True,
                "runner": cur.runner,
                "engine": cur.engine,
                "model": cur.model,
                "auth": cur.auth,
                "storage": cur.storage,
                "workspace_set": bool(cur.workspace),
                "company": cur.company.get("name", ""),
                "core": _core_status()}

    from server.api.convert import router as convert_router
    from server.api.works import router as works_router
    from server.api.settings import router as settings_router
    from server.api.dart import router as dart_router
    from server.api.edit import router as edit_router
    from server.api.reconcile import router as reconcile_router
    from server.api.forms import router as forms_router
    from server.api.viewer import router as viewer_router
    from server.api.calendar import router as calendar_router
    from server.api.search import router as search_router
    from server.api.usage import router as usage_router
    from server.api.events import router as events_router
    from server.api.research import router as research_router
    from server.api.krx import router as krx_router
    from server.api.auth import router as auth_router
    from server.api.drive import router as drive_router
    from server.api.xbrl import router as xbrl_router
    from server.api.manifest import router as manifest_router
    app.include_router(convert_router)
    app.include_router(works_router)
    from server.api.work_links import router as work_links_router
    app.include_router(work_links_router)
    app.include_router(settings_router)
    app.include_router(dart_router)
    app.include_router(edit_router)
    app.include_router(reconcile_router)
    app.include_router(forms_router)
    app.include_router(viewer_router)
    app.include_router(events_router)
    app.include_router(calendar_router)
    app.include_router(usage_router)
    app.include_router(search_router)
    app.include_router(research_router)
    app.include_router(krx_router)
    app.include_router(auth_router)
    app.include_router(drive_router)
    app.include_router(xbrl_router)
    app.include_router(manifest_router)
    from server.api.skills import router as skills_router
    from server.api.mcp import router as mcp_router
    from server.api.mcp_tools import router as mcp_tools_router
    from server.api.agent_tools import router as agent_tools_router
    from server.api.contrib import router as contrib_router
    from server.api.update import router as update_router
    app.include_router(skills_router)
    app.include_router(mcp_router)
    app.include_router(mcp_tools_router)
    app.include_router(agent_tools_router)

    app.include_router(contrib_router)
    app.include_router(update_router)
    from server.api.ask import router as ask_router
    from server.api.automations import router as automations_router
    app.include_router(ask_router)
    app.include_router(automations_router)

    from fastapi.responses import JSONResponse
    from server.adapters.auth import is_public
    from server.adapters.auth import google as _g

    @app.middleware("http")
    async def _auth_gate(request, call_next):
        note_runtime_port(request)
        from core import execution
        if execution.updating() and request.method not in ('GET', 'HEAD', 'OPTIONS'):
            return JSONResponse(status_code=409, content={'detail': '업데이트 중입니다. 다시 연결되면 저장하거나 실행하세요.'})
        st = Settings.load()
        if st.auth == "google" and not is_public(request.url.path):
            user = _g.verify(request.cookies.get(_g.COOKIE, "") or "")
            if not user:
                if request.url.path.startswith("/api/"):
                    return JSONResponse(status_code=401,
                                        content={"detail": "로그인이 필요합니다.",
                                                 "login_url": "/auth/login"})
                from fastapi.responses import RedirectResponse as _RR
                return _RR("/auth/login")
            request.state.user = user
        return await call_next(request)

    @app.middleware("http")
    async def _slow_requests(request, call_next):
        import time as _time
        t0 = _time.perf_counter()
        response = await call_next(request)
        took = _time.perf_counter() - t0
        if took >= 1.0 and request.url.path.startswith("/api/"):
            from core import slowlog
            slowlog.note(f"{request.method} {request.url.path} {response.status_code}", took)
        return response

    from fastapi.responses import HTMLResponse, Response
    from server.ui.index import HTML as _INDEX_HTML
    from server.ui import brand

    @app.get("/", response_class=HTMLResponse)
    def index():
        return HTMLResponse(_INDEX_HTML, headers={"Cache-Control": "no-store"})

    @app.get("/logo")
    def logo():
        if brand.LOGO_PNG.exists():
            return Response(brand.LOGO_PNG.read_bytes(), media_type="image/png",
                            headers={"Cache-Control": "public, max-age=3600"})
        return Response(brand.LOGO_SVG, media_type="image/svg+xml")

    @app.get("/favicon.ico")
    def favicon():
        return Response(brand.LOGO_SVG, media_type="image/svg+xml")

    return app


app = create_app()

if __name__ == "__main__":
    import uvicorn
    import webbrowser
    print("==================================================")
    print("  ✓ KINDart 실행 완료! 웹 브라우저에서 접속하세요:")
    print("    👉 http://localhost:8899")
    print("==================================================")
    webbrowser.open("http://localhost:8899")
    uvicorn.run(app, host="127.0.0.1", port=8899)
