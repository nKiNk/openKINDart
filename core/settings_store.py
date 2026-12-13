from __future__ import annotations

import json
import os
import re
from pathlib import Path

import yaml

from core.config import home

SECRET_KEYS = ("anthropic_api_key", "gemini_api_key", "openai_api_key",
               "solar_api_key", "vercel_api_key", "typesafe_api_key", "opendart_api_keys", "law_oc",
               "google_client_id", "google_client_secret",
               "google_drive_token", "google_drive_folder")


def _secrets_path() -> Path:
    return home() / "secrets.json"


def load_secrets() -> dict:
    p = _secrets_path()
    if not p.exists():
        return {}
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return {}


def has_dart_key() -> bool:
    return bool((load_secrets() or {}).get("opendart_api_keys"))


def save_secrets(patch: dict) -> None:
    cur = load_secrets()
    for k, v in patch.items():
        if k not in SECRET_KEYS:
            continue
        if k == "opendart_api_keys":
            keys = [s.strip() for s in (v if isinstance(v, list) else str(v).replace("\n", ",").split(","))]
            keys = [s for s in keys if s and "*" not in s]
            if keys:
                cur[k] = keys
        else:
            s = str(v or "").strip()
            if not s or "*" in s:
                continue
            if k == "anthropic_api_key" and s.startswith("sk-ant-oat"):
                raise ValueError(
                    "OAuth 토큰(sk-ant-oat…)은 API 키가 아닙니다. "
                    "console.anthropic.com 에서 발급한 sk-ant-api… 키를 넣거나, "
                    "터미널에서 `claude` 로 로그인해 CLI 세션을 쓰세요.")
            cur[k] = s
    _write_secrets(cur)


def _write_secrets(cur: dict) -> None:
    p = _secrets_path()
    from core import fsatomic
    fsatomic.write_bytes(p, json.dumps(cur, ensure_ascii=False, indent=1).encode("utf-8"), mode=0o600)
    try:
        os.chmod(p, 0o600)
    except Exception:
        pass


def add_dart_keys(text) -> dict:
    cur = load_secrets()
    keys = list(cur.get("opendart_api_keys") or [])
    added = dup = bad = 0
    for tok in re.split(r"[\s,;]+", str(text or "")):
        tok = tok.strip().strip("\"'")
        if not tok:
            continue
        if "*" in tok or "•" in tok or len(tok) < 8:
            bad += 1
        elif tok in keys:
            dup += 1
        else:
            keys.append(tok)
            added += 1
    if added:
        cur["opendart_api_keys"] = keys
        _write_secrets(cur)
    return {"added": added, "duplicate": dup, "rejected": bad,
            "keys": [mask(k) for k in keys]}


def remove_dart_key(index: int, masked: str) -> dict:
    cur = load_secrets()
    keys = list(cur.get("opendart_api_keys") or [])
    if not 0 <= index < len(keys) or mask(keys[index]) != str(masked or ""):
        raise ValueError("키 목록이 바뀌었습니다. 다시 불러온 뒤 지우세요.")
    del keys[index]
    if keys:
        cur["opendart_api_keys"] = keys
    else:
        cur.pop("opendart_api_keys", None)
    _write_secrets(cur)
    return {"keys": [mask(k) for k in keys]}


def mask(v: str) -> str:
    v = str(v or "")
    return "" if not v else (v[:4] + "*" * max(4, len(v) - 8) + v[-4:] if len(v) > 8 else "*" * len(v))


def masked_secrets() -> dict:
    s = load_secrets()
    return {"anthropic_api_key": mask(s.get("anthropic_api_key", "")),
            "gemini_api_key": mask(s.get("gemini_api_key", "")),
            "openai_api_key": mask(s.get("openai_api_key", "")),
            "solar_api_key": mask(s.get("solar_api_key", "")),
            "vercel_api_key": mask(s.get("vercel_api_key", "")),
            "typesafe_api_key": mask(s.get("typesafe_api_key", "")),
            "law_oc": mask(s.get("law_oc", "")),
            "google_client_id": mask(s.get("google_client_id", "")),
            "google_client_secret": mask(s.get("google_client_secret", "")),
            "opendart_api_keys": [mask(k) for k in (s.get("opendart_api_keys") or [])]}


CLI_API_KEYS = {
    "claude_code": ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN",
                    "ANTHROPIC_BASE_URL"),
    "codex": ("OPENAI_API_KEY", "OPENAI_BASE_URL"),
}


def agent_env(engine: str = "") -> dict:
    s = load_secrets()
    env = {"KINDART_HOME": str(home()), "PYINSTALLER_RESET_ENVIRONMENT": "1"}
    if s.get("anthropic_api_key"):
        env["ANTHROPIC_API_KEY"] = s["anthropic_api_key"]
    if s.get("gemini_api_key"):
        env["GEMINI_API_KEY"] = s["gemini_api_key"]
    if s.get("openai_api_key"):
        env["OPENAI_API_KEY"] = s["openai_api_key"]
    if s.get("solar_api_key"):
        env["UPSTAGE_API_KEY"] = s["solar_api_key"]
    if s.get("opendart_api_keys"):
        env["OPENDART_API_KEY"] = ",".join(s["opendart_api_keys"])
    for k in CLI_API_KEYS.get(str(engine or ""), ()):
        env.pop(k, None)
        env[k] = ""
    return env


def load_config() -> dict:
    p = home() / "kindart.yaml"
    if not p.exists():
        return {}
    try:
        return yaml.safe_load(p.read_text(encoding="utf-8")) or {}
    except Exception:
        return {}


def save_config(patch: dict) -> dict:
    h = home()
    h.mkdir(parents=True, exist_ok=True)
    cfg_p, comp_p = h / "kindart.yaml", h / "company.yaml"
    cfg = yaml.safe_load(cfg_p.read_text(encoding="utf-8")) if cfg_p.exists() else {}
    comp = yaml.safe_load(comp_p.read_text(encoding="utf-8")) if comp_p.exists() else {}
    cfg, comp = (cfg or {}), (comp or {})
    if "jev_enabled" in patch:
        if type(patch["jev_enabled"]) is not bool:
            raise ValueError("JEV 모드 사용 여부를 선택하세요.")
        cfg["jev_enabled"] = patch["jev_enabled"]
    if patch.get("extraction_model") is not None:
        cfg["extraction_model"] = str(patch["extraction_model"]).strip()
    elif patch.get("engine") and patch["engine"] != cfg.get("engine"):
        cfg["extraction_model"] = ""
    if "effort" in patch and patch["effort"] is not None:
        ef = str(patch["effort"] or "").strip().lower()
        cfg["effort"] = ef if ef in ("low", "medium", "high", "xhigh", "max") else ""
    for k in ("runner", "engine", "workspace", "auth", "allowed_domain",
              "install_dir", "export_dir"):
        if patch.get(k):
            cfg[k] = patch[k]
    if isinstance(patch.get("refresh_days"), dict):
        cfg["refresh_days"] = patch["refresh_days"]
    if patch.get("refresh_defaults_seen"):
        cfg["refresh_defaults_seen"] = True
    if isinstance(patch.get("cli_models_seen"), dict):
        cfg["cli_models_seen"] = patch["cli_models_seen"]
    if isinstance(patch.get("refresh_last"), dict):
        cfg["refresh_last"] = patch["refresh_last"]
    if "model" in patch:
        m = str(patch.get("model") or "").strip()
        if m:
            cfg["model"] = m
        else:
            cfg.pop("model", None)
    for k in ("name", "slug", "corp_code", "is_listed", "market", "listing_date",
              "fiscal_year_end_month", "period_current"):
        if patch.get("company", {}).get(k) is not None:
            comp[k] = patch["company"][k]
    from core import fsatomic
    fsatomic.write_text(cfg_p, yaml.safe_dump(cfg, allow_unicode=True, sort_keys=False))
    fsatomic.write_text(comp_p, yaml.safe_dump(comp, allow_unicode=True, sort_keys=False))
    return {"config": cfg, "company": comp}
