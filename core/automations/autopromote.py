from __future__ import annotations


def recommended_payload(draft: dict) -> dict:
    fields = {}
    for p in draft.get("params") or []:
        if p.get("secret"):
            continue
        fields[p["key"]] = {"mode": p.get("mode") or "original",
                            "value": str(p.get("suggested", p.get("default", "")))}
    expected = list(draft.get("output_candidates") or [])
    return {"name": draft["name"], "fields": fields, "expected": expected,
            "output_mode": "files" if expected else "log", "output_rules": draft.get("output_rules", {})}


def _ask(prompt: str, name: str) -> str:
    from core.config import Settings
    from core import settings_store as ss
    from server.adapters.agent import api_runner as ar
    from server.adapters.agent.engines import resolve_model
    st = Settings.load()
    key = ss.load_secrets().get(f"{st.engine}_api_key") or ""
    return ar.ask_once(st.engine, key, resolve_model(st.engine, st.model), prompt,
                       timeout=240, tid=f"autopromote:{name}")


def try_register(skill_name: str) -> dict:
    from core.skills import store as sk
    from core.automations import promotion, analysis, promote, store as au
    from server.api.automations import _find_script_at, _prepare_draft, _fill_secrets
    s = sk.get(skill_name)
    if not s:
        return {"ok": False, "reason": "스킬 없음"}
    if not s.get("automatable") or not str(s.get("script") or "").strip():
        return {"ok": False, "reason": "자동화 대상 아님(판정 없음 또는 스크립트 없음)"}
    have = {au.slug(v) for m in au.list_all() for v in (m.get("name"), m.get("source")) if v}
    if au.slug(skill_name) in have:
        return {"ok": True, "already": True, "name": skill_name}
    code, entry, src_dir = _find_script_at(s)
    if not code or not src_dir:
        return {"ok": False, "reason": f"원본 스크립트를 찾지 못함: {s.get('script')}"}
    public = _prepare_draft(s, src_dir, entry)
    draft = promotion.load(public["id"])
    if draft.get("state") in {"registered", "discarded"}:
        return {"ok": False, "reason": f"초안 상태 {draft.get('state')}", "draft": draft["id"]}
    guidance = s.get("body", "")
    if analysis.missing(draft):
        try:
            resp = promote._first_json(_ask(promote.meaning_prompt(draft, guidance), skill_name))
            if resp.get("error"):
                raise ValueError(str(resp["error"]))
            analysis.apply(draft, resp.get("fields"), guidance)
            promotion.recommend(draft, resp.get("fields") or [])
            draft["analysis_required"] = False
        except Exception as exc:
            draft["analysis_error"] = str(exc)[:300]
        promotion.save(draft)
    payload = recommended_payload(draft)
    from core.config import Settings
    from core import settings_store as ss
    result = promotion.trial(draft["id"], payload, _fill_secrets, ss.agent_env(Settings.load().engine))
    if result.get("state") != "passed":
        why = str((result.get("result") or {}).get("stderr") or "")[:200] or "산출물 없음"
        return {"ok": False, "reason": "시운전 실패: " + why, "draft": draft["id"]}
    reg = promotion.register(draft["id"])
    try:
        s["automation"] = reg["name"]
        sk.save(s)
    except Exception:
        pass
    return {"ok": True, "name": reg["name"], "draft": draft["id"]}
