from __future__ import annotations

import json
import threading
import time
from pathlib import Path

from core.skills import review as rv
from core.skills import store as sk

LOG_NAME = "skill_review.log"


def _log(line: str) -> None:
    try:
        p = sk.home() / "logs" / LOG_NAME
        p.parent.mkdir(parents=True, exist_ok=True)
        with p.open("a", encoding="utf-8") as f:
            f.write(f"{time.strftime('%Y-%m-%dT%H:%M:%S')} {line}\n")
    except Exception:
        pass


def settings() -> dict:
    p = sk.home() / "skills.json"
    d = {}
    if p.is_file():
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
        except Exception:
            d = {}
    return {"auto": bool(d.get("auto", True)),
            "enabled": bool(d.get("enabled", True)),
            "auto_register": bool(d.get("auto_register", True)),
            "min_turns": int(d.get("min_turns") or rv.MIN_TURNS_DEFAULT)}


def save_settings(patch: dict) -> dict:
    cur = settings()
    for k in ("auto", "enabled", "auto_register"):
        if k in patch:
            cur[k] = bool(patch[k])
    if "min_turns" in patch:
        try:
            cur["min_turns"] = max(1, int(patch["min_turns"]))
        except Exception:
            pass
    p = sk.home() / "skills.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(cur, ensure_ascii=False, indent=2), encoding="utf-8")
    return cur


def _deliverables(workspace: str | Path) -> list[str]:
    try:
        base = Path(workspace)
        return sorted(p.name for p in base.rglob("*") if p.is_file())[:40]
    except Exception:
        return []


def review_now(tid: str, log_path: str, instructions: str, summary: str,
               workspace: str, force: bool = False) -> dict:
    cfg = settings()
    if not cfg["enabled"] and not force:
        return {"ok": False, "reason": "스킬 검토가 꺼져 있습니다."}
    shape = rv.run_shape(log_path)
    if not force and not rv.worth_review(shape, cfg["min_turns"]):
        return {"ok": True, "decision": "skip",
                "why": f"도구 {shape['turns']}턴 — 기준({cfg['min_turns']}턴) 미만"}

    from core.config import Settings
    from core import settings_store as ss
    from server.adapters.agent import api_runner as ar
    from server.adapters.agent.engines import resolve_model

    st = Settings.load()
    key = (ss.load_secrets().get(f"{st.engine}_api_key") or "")
    if ar.needs_key(st.engine) and not key:
        return {"ok": False, "reason": f"{st.engine} API 키가 없어 검토할 수 없습니다."}
    prompt = rv.build_prompt(instructions, shape, _deliverables(workspace), summary)
    raw = ar.ask_once(st.engine, key, resolve_model(st.engine, st.model), prompt,
                      tid=f"skill-review:{tid}")
    v = rv.parse_verdict(raw)
    if not v:
        _log(f"{tid} 판정 파싱 실패: {raw[:200]!r}")
        return {"ok": False, "reason": "판정을 읽지 못했습니다.", "raw": raw[:400]}
    out = rv.apply_verdict(v, tid, cfg["auto"])
    _log(f"{tid} {out.get('decision')} {out.get('name','')} "
         f"(turns={shape['turns']}, auto={cfg['auto']}) — {out.get('why','')[:120]}")
    if (cfg.get("auto_register", True) and out.get("adopted") and out.get("decision") in ("new", "improve")
            and v.get("automatable") and str(v.get("script") or "").strip()):
        try:
            from core.automations import autopromote
            got = autopromote.try_register(out["name"])
            out["automation"] = got
            _log(f"{tid} 자동 작업 {'등록' if got.get('ok') and got.get('name') else '보류'}: "
                 f"{got.get('name') or got.get('reason') or ''}")
        except Exception as e:
            _log(f"{tid} 자동 작업 등록 실패: {type(e).__name__}: {e}")
    return out


def review_async(tid: str, log_path: str | None, instructions: str, summary: str,
                 workspace: str) -> None:
    if not log_path:
        return
    def _go():
        try:
            review_now(tid, log_path, instructions, summary, workspace)
        except Exception as e:
            _log(f"{tid} 검토 오류: {type(e).__name__}: {e}")
    from contextvars import copy_context
    ctx=copy_context()
    threading.Thread(target=ctx.run,args=(_go,),daemon=True).start()
