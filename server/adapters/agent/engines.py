from __future__ import annotations

import base64
import json
import re


def _salvage_json(stdout: str) -> dict | None:
    txt = (stdout or "").strip()
    try:
        return json.loads(txt)
    except Exception:
        pass
    fallback = final = None
    for line in txt.splitlines():
        line = line.strip()
        if not (line.startswith("{") and line.endswith("}")):
            continue
        try:
            d = json.loads(line)
        except Exception:
            continue
        if "result" in d or "is_error" in d:
            final = d
        fallback = fallback or d
    if final is not None:
        return final
    i, j = txt.find("{"), txt.rfind("}")
    if 0 <= i < j:
        try:
            return json.loads(txt[i:j + 1])
        except Exception:
            pass
    return fallback


def _snippet(stdout: str, n: int = 160) -> str:
    t = " ".join((stdout or "").split())
    return (t[:n] + "…") if len(t) > n else (t or "(출력 없음)")


def _reset_ko(s: str) -> str:
    m = re.search(r"(\d{1,2})(?::(\d{2}))?\s*(am|pm)", s or "", re.I)
    if not m:
        return (s or "").strip()
    h, mi, ap = int(m.group(1)), m.group(2), m.group(3).lower()
    return f"{'오전' if ap == 'am' else '오후'} {h}시" + (f" {int(mi)}분" if mi and int(mi) else "")


def explain_cli_error(msg: str) -> str:
    m = (msg or "").strip()
    low = m.lower()
    tail = f" (원문: {m[:160]})" if m else ""
    if re.search(r"failed to authenticate|oauth (session|token)|invalid api key|please run /login|not logged in", low):
        return ("Claude 로그인이 만료됐습니다. 환경설정 › 연결 › AI 에이전트의 [지금 확인]을 누르거나, 터미널에서 "
                "claude 를 실행해 다시 로그인한 뒤 다시 요청하세요." + tail)
    if re.search(r"out of usage credits|switch to another model", low):
        return "이 모델의 구독 사용량을 다 썼습니다. 요청란에서 다른 모델을 고르거나, 환경설정에서 API 키로 바꿔 쓰세요." + tail
    if re.search(r"session limit|usage limit|weekly limit|limit reached|rate limit|\b429\b", low):
        r = re.search(r"resets?\s+(?:at\s+)?([^·\n]+)", m, re.I)
        when = f" 재설정 시각: {_reset_ko(r.group(1))}." if r else ""
        return f"구독 사용 한도에 닿았습니다.{when} 그 뒤에 다시 요청하거나, 환경설정에서 API 키로 바꿔 쓰세요." + tail
    if re.search(r"credit balance|insufficient|billing", low):
        return "API 잔액이 부족합니다. LLM공급자 콘솔에서 충전하거나 구독(CLI)으로 바꾸세요." + tail
    if re.search(r"overloaded|\b529\b|\b5\d\d\b.*error|internal server error", low):
        return "LLM공급자 서버가 혼잡합니다. 잠시 뒤 다시 요청하세요." + tail
    if re.search(r"prompt is too long|context length|too many tokens", low):
        return "대화가 너무 길어졌습니다. 새 작업으로 시작하거나 요청을 나눠 주세요." + tail
    return m


def _parse_anthropic(stdout: str) -> tuple[bool, str]:
    if not (stdout or "").strip():
        return False, ("빈 응답(출력 없음) — 사용량 한도(quota)에 걸렸거나 로그인이 "
                       "풀렸을 수 있습니다. 환경설정의 [지금 확인]으로 점검하세요.")
    d = _salvage_json(stdout)
    if d is None:
        return False, ("응답을 해석할 수 없음(JSON 형식이 아님) — CLI 출력: "
                       + _snippet(stdout))
    if d.get("is_error"):
        return False, explain_cli_error((d.get("result") or d.get("subtype") or "실행 중 오류").strip())
    result = (d.get("result") or "").strip()
    if not result:
        return False, "빈 응답 — 사용량 한도(quota)에 걸렸을 가능성이 있습니다."
    return True, result


def _parse_codex(stdout: str) -> tuple[bool, str]:
    text, err = [], ""
    for line in (stdout or "").splitlines():
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            d = json.loads(line)
        except Exception:
            continue
        t = str(d.get("type") or "")
        if t == "item.completed":
            it = d.get("item") or {}
            if str(it.get("type") or "") == "agent_message":
                text.append(str(it.get("text") or ""))
        elif t in ("turn.failed", "error"):
            err = str(d.get("message") or d.get("error") or "실행 실패")
    body = "\n".join(x for x in text if x).strip()
    if err:
        return False, (body + "\n\n실행 오류: " + err) if body else err
    if not body:
        return False, "빈 응답 — CLI 가 답을 내지 않았습니다(로그인·설정을 확인하세요)."
    return True, body


def cli_event(engine: str, event: dict) -> str:
    if engine == "codex":
        kind = event.get("type", "")
        item = event.get("item") or {}
        typ = item.get("type")
        if kind in {"turn.failed", "error"}:
            return "실행 오류: " + str(event.get("message") or event.get("error") or "실행 실패")[:180]
        if kind not in {"item.started", "item.completed"}:
            return "에이전트 응답 시작" if kind == "turn.started" else ""
        done = kind == "item.completed"
        if typ == "command_execution":
            code = item.get("exit_code")
            state = ("완료" if code in (0, None) else f"실패 ({code})") if done else "실행 중"
            return f"명령 {state}: " + " ".join(str(item.get("command") or "").split())[:120]
        if typ == "mcp_tool_call":
            return f"도구 {'완료' if done else '실행 중'}: " + str(item.get("tool") or "조회")[:120]
        if typ == "web_search":
            return f"검색 {'완료' if done else '중'}: " + str(item.get("query") or "")[:120]
        if typ == "file_change":
            return "파일 변경: " + ", ".join(str(x.get("path", "")) for x in item.get("changes", []))[:160]
        if typ == "agent_message" and done:
            return "답변 수신: " + str(item.get("text") or "").split("\n")[0][:120]
    elif engine in {"claude_code", "anthropic"}:
        if event.get("type") == "assistant":
            lines = []
            for block in (event.get("message") or {}).get("content", []):
                if block.get("type") == "tool_use":
                    args = block.get("input") or {}
                    label = args.get("description") or args.get("file_path") or args.get("path") or args.get("query") or block.get("name", "")
                    lines.append("도구 실행: " + str(label)[:180])
                elif block.get("type") == "text":
                    lines.append("답변 수신: " + str(block.get("text", "")).split("\n")[0][:120])
            return " · ".join(lines)
    elif engine == "antigravity":
        step = event.get("step_update") or {}
        if event.get("event") == "step_update" and step.get("step_type") == "tool":
            info = step.get("tool_info") or {}
            label = antigravity_tool_label(step.get("tool_name") or info.get("name") or "", info.get("parameters"))
            if step.get("state") == "ACTIVE":
                return "도구 실행: " + label
            return ("도구 실패: " if info.get("error") else "도구 완료: ") + label
        if event.get("event") == "result":
            r = event.get("result") or {}
            if str(r.get("status") or "") != "SUCCESS":
                return "실행 오류: " + str(r.get("error") or r.get("status") or "실행 실패")[:180]
            return "답변 수신: " + str(r.get("response") or "").split("\n")[0][:120]
    elif event.get("type") == "text":
        return str(event.get("text", ""))[:180]
    return ""


def antigravity_tool_label(name: str, params) -> str:
    p = params if isinstance(params, dict) else {}
    for key in ("ToolName", "CommandLine", "Path", "TargetFile", "AbsolutePath", "Query", "Url"):
        v = p.get(key)
        if isinstance(v, str) and v.strip():
            return (f"{name}: " if key != "ToolName" else "") + " ".join(v.split())[:160]
    return str(name or "도구")[:160]


def codex_usage(stdout: str) -> tuple[int, int]:
    for line in reversed((stdout or "").splitlines()):
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            u = (json.loads(line).get("usage") or {})
        except Exception:
            continue
        if u:
            return (int(u.get("input_tokens") or 0), int(u.get("output_tokens") or 0))
    return (0, 0)


def cli_usage(engine: str, stdout: str) -> tuple[int, int]:
    if engine == "codex":
        return codex_usage(stdout)
    if engine == "antigravity":
        u = antigravity_result(stdout).get("usage") or {}
        try:
            return (int(u.get("input_tokens") or 0) + int(u.get("cache_read_tokens") or 0), int(u.get("output_tokens") or 0))
        except (TypeError, ValueError):
            return (0, 0)
    try:
        d = _salvage_json(stdout) or {}
        u = d.get("usage") or {}
        ti = (int(u.get("input_tokens") or 0)
              + int(u.get("cache_creation_input_tokens") or 0)
              + int(u.get("cache_read_input_tokens") or 0))
        return (ti, int(u.get("output_tokens") or 0))
    except Exception:
        return (0, 0)


def codex_model() -> str:
    from pathlib import Path as _P
    p = _P.home() / ".codex" / "config.toml"
    try:
        for line in p.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line.startswith("model") and "=" in line:
                k, v = line.split("=", 1)
                if k.strip() == "model":
                    return v.strip().strip('"').strip("'")
    except Exception:
        pass
    return ""


def antigravity_result(stdout: str) -> dict:
    for line in reversed((stdout or "").splitlines()):
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            d = json.loads(line)
        except ValueError:
            continue
        if not isinstance(d, dict):
            continue
        if d.get("event") == "result" and isinstance(d.get("result"), dict):
            return d["result"]
        if "status" in d and "conversation_id" in d:
            return d
    return {}


def explain_antigravity_error(text: str) -> str:
    raw = " ".join(str(text or "").split())
    low = raw.lower()
    tail = f" ({raw[:160]})" if raw else ""
    if "authentication required" in low or "not signed in" in low or "sign in" in low:
        return "Antigravity 로그인이 필요합니다. 터미널에서 agy 를 실행해 구글 계정으로 로그인하세요." + tail
    if "no capacity available" in low or "unavailable" in low or "code 503" in low:
        return "모델 서버에 여유가 없습니다. 잠시 뒤 다시 하거나 요청란에서 다른 모델을 고르세요." + tail
    if "resource_exhausted" in low or "quota" in low or "code 429" in low or "rate limit" in low:
        return "Antigravity 사용 한도를 다 썼습니다. 한도가 풀린 뒤 다시 하거나 다른 LLM공급자를 고르세요." + tail
    return "Antigravity 실행 오류" + (": " + raw[:200] if raw else "")


def _parse_antigravity(stdout: str) -> tuple[bool, str]:
    r = antigravity_result(stdout)
    if not r:
        return False, "빈 응답 — Antigravity CLI 가 결과를 내지 않았습니다(로그인·설정을 확인하세요)."
    text = str(r.get("response") or "").strip()
    if str(r.get("status") or "") == "SUCCESS" and text:
        return True, text
    return False, explain_antigravity_error(r.get("error") or r.get("status") or "")


def _parse_plain(stdout: str) -> tuple[bool, str]:
    text = (stdout or "").strip()
    if not text:
        return False, "빈 응답 — CLI 가 아무 것도 출력하지 않았습니다(로그인·설정을 확인하세요)."
    return True, text


ENGINES: dict[str, list[str]] = {
    "anthropic": ["claude", "-p", "{prompt}", "--permission-mode", "bypassPermissions",
                  "--output-format", "json"],
    "gemini": ["gemini", "-p", "{prompt}", "--yolo"],
    "claude_code": ["claude", "-p", "{prompt}", "--permission-mode", "bypassPermissions",
                    "--output-format", "json"],
    "codex": ["codex", "exec", "--json", "--skip-git-repo-check",
              "-s", "workspace-write", "{prompt}"],
    "antigravity": ["agy", "--input-format", "stream-json", "--output-format", "stream-json",
                    "--dangerously-skip-permissions", "--print-timeout", "24h"],
}

ENGINE_PARSERS: dict[str, "callable"] = {
    "anthropic": _parse_anthropic,
    "gemini": _parse_plain,
    "claude_code": _parse_anthropic,
    "codex": _parse_codex,
    "antigravity": _parse_antigravity,
}

CLI_ONLY = frozenset({"claude_code", "codex", "antigravity"})

CLI_BIN: dict[str, str] = {e: c[0] for e, c in ENGINES.items()}

def cli_diag(binname: str) -> str:
    import os as _os
    import shutil as _sh
    seen = []
    for ext in ("", ".exe", ".cmd", ".bat", ".ps1"):
        got = _sh.which(binname + ext)
        if got:
            seen.append(_os.path.basename(got))
    if not seen:
        return ""
    return "찾은 것: " + ", ".join(dict.fromkeys(seen))


_WIN_RUNNABLE = (".exe", ".cmd", ".bat", ".com")


def _windows_registry_path() -> list[str]:
    try:
        import os as _os
        import winreg
    except ImportError:
        return []
    out = []
    for hive, key in ((winreg.HKEY_CURRENT_USER, r"Environment"),
                      (winreg.HKEY_LOCAL_MACHINE,
                       r"SYSTEM\CurrentControlSet\Control\Session Manager\Environment")):
        try:
            with winreg.OpenKey(hive, key) as k:
                val, _ = winreg.QueryValueEx(k, "Path")
            out += [_os.path.expandvars(x) for x in str(val).split(";") if x.strip()]
        except OSError:
            continue
    return out


def cli_search_path(windows: bool | None = None) -> str:
    import os as _os
    from pathlib import Path as _P
    if windows is None:
        windows = (_os.name == "nt")
    home = _P.home()
    if windows:
        la, ad = _os.environ.get("LOCALAPPDATA", ""), _os.environ.get("APPDATA", "")
        extra = [str(home / ".local" / "bin")]
        if la:
            extra.append(str(_P(la) / "Programs" / "OpenAI" / "Codex" / "bin"))
            extra.append(str(_P(la) / "agy" / "bin"))
        if ad:
            extra.append(str(_P(ad) / "npm"))
        extra += _windows_registry_path()
    else:
        extra = [str(home / ".local" / "bin"), "/opt/homebrew/bin", "/usr/local/bin"]
    seen, out = set(), []
    for d in (_os.environ.get("PATH", "").split(_os.pathsep) + extra):
        if d and d not in seen:
            seen.add(d)
            out.append(d)
    return _os.pathsep.join(out)


def resolve_cli(binname: str, windows: bool | None = None, which=None) -> str:
    import os as _os
    import shutil as _sh
    if windows is None:
        windows = (_os.name == "nt")
    search = cli_search_path(windows)
    base = which or _sh.which
    which = lambda name: base(name, path=search)
    hit = which(binname)
    if not windows:
        return hit or ""
    if hit and hit.lower().endswith(_WIN_RUNNABLE):
        return hit
    for ext in _WIN_RUNNABLE:
        got = which(binname + ext)
        if got:
            return got
    if hit:
        for ext in _WIN_RUNNABLE:
            cand = hit + ext if "." not in _os.path.basename(hit) else \
                _os.path.splitext(hit)[0] + ext
            if _os.path.isfile(cand):
                return cand
    return ""

CLI_MODELS: dict[str, list[dict]] = {
    "claude_code": [{"id": "opus", "label": "opus"},
                    {"id": "sonnet", "label": "sonnet"},
                    {"id": "haiku", "label": "haiku"}],
    "codex": [],
    "antigravity": [{"id": "gemini-3.8-flash-high", "label": "Gemini 3.8 Flash (High)"},
                    {"id": "gemini-3.8-flash-medium", "label": "Gemini 3.8 Flash (Medium)"},
                    {"id": "gemini-3.8-flash-low", "label": "Gemini 3.8 Flash (Low)"}],
}

_AGY_MODELS_SEEN: dict = {}
AGY_MODELS_TTL = 600


def antigravity_models(exe: str, timeout: int = 20) -> list[dict]:
    import subprocess as _sp
    import time as _t
    hit = _AGY_MODELS_SEEN.get(exe)
    if hit and _t.monotonic() - hit[0] < AGY_MODELS_TTL:
        return list(hit[1])
    try:
        r = _sp.run([exe, "models"], capture_output=True, text=True, encoding="utf-8", errors="replace",
                    timeout=timeout, stdin=_sp.DEVNULL,
                    creationflags=getattr(_sp, "CREATE_NO_WINDOW", 0))
    except Exception:
        return []
    out = []
    for line in (r.stdout or "").splitlines():
        slug, _, label = line.strip().partition("\t")
        if slug and " " not in slug:
            out.append({"id": slug, "label": (label or slug).strip()})
    if out:
        _AGY_MODELS_SEEN[exe] = (_t.monotonic(), list(out))
    return out


WINDOWS_INSTALL_PRELUDE = """$ErrorActionPreference = 'Stop'
$env:PSModulePath = [IO.Path]::Combine($PSHOME, 'Modules')
Import-Module Microsoft.PowerShell.Utility -ErrorAction Stop
Get-Command Get-FileHash -ErrorAction Stop | Out-Null
"""


def windows_install_command(script: str) -> str:
    encoded = base64.b64encode((WINDOWS_INSTALL_PRELUDE + script).encode('utf-16le')).decode('ascii')
    return 'powershell.exe -NoProfile -ExecutionPolicy Bypass -EncodedCommand ' + encoded


_CLAUDE_PS = "Invoke-RestMethod https://claude.ai/install.ps1 | Invoke-Expression"
_CODEX_PS = "Invoke-RestMethod https://chatgpt.com/codex/install.ps1 | Invoke-Expression"
_AGY_PS = "Invoke-RestMethod https://antigravity.google/cli/install.ps1 | Invoke-Expression"
_CLAUDE = {"mac": "curl -fsSL https://claude.ai/install.sh | bash",
           "win": windows_install_command(_CLAUDE_PS), "win_ps": _CLAUDE_PS,
           "bin_mac": "~/.local/bin/claude", "bin_win": r"$env:USERPROFILE\.local\bin\claude.exe",
           "url": "https://code.claude.com/docs/en/setup",
           "app": "Claude 데스크톱 앱",
           "login": "claude auth login"}
CLI_INSTALL: dict[str, dict] = {
    "claude_code": _CLAUDE,
    "anthropic": _CLAUDE,
    "codex": {"mac": "curl -fsSL https://chatgpt.com/codex/install.sh | sh",
              "win": windows_install_command(_CODEX_PS), "win_ps": _CODEX_PS,
              "bin_mac": "~/.local/bin/codex",
              "bin_win": r"$env:LOCALAPPDATA\Programs\OpenAI\Codex\bin\codex.exe",
              "url": "https://learn.chatgpt.com/docs/codex/cli",
              "app": "ChatGPT·Codex 앱",
              "login": "codex login"},
    "antigravity": {"mac": "curl -fsSL https://antigravity.google/cli/install.sh | bash",
                    "win": windows_install_command(_AGY_PS), "win_ps": _AGY_PS,
                    "bin_mac": "~/.local/bin/agy", "bin_win": r"$env:LOCALAPPDATA\agy\bin\agy.exe",
                    "url": "https://antigravity.google/docs/cli/headless",
                    "app": "Antigravity 앱",
                    "login": "agy"},
    "gemini": {"mac": "npm install -g @google/gemini-cli",
               "win": "npm install -g @google/gemini-cli",
               "url": "https://github.com/google-gemini/gemini-cli",
               "login": "gemini"},
}


def install_for(engine: str, windows: bool | None = None) -> dict:
    import os as _os
    if windows is None:
        windows = (_os.name == "nt")
    ins = CLI_INSTALL.get(engine) or {}
    if not ins:
        return {}
    return {"cmd": ins["win" if windows else "mac"], "url": ins["url"], "login": ins["login"],
            "app": ins.get("app", "")}


def cli_model_used(stdout: str) -> str:
    try:
        d = json.loads(stdout)
        best, most = "", -1
        for v in (d.get("modelUsage") or {}).values():
            m = str((v or {}).get("canonicalModel") or "").strip()
            if not m:
                continue
            n = (int((v or {}).get("cacheCreationInputTokens") or 0)
                 + int((v or {}).get("cacheReadInputTokens") or 0))
            if n > most:
                best, most = m, n
        return best
    except Exception:
        return ""


EFFORT_LEVELS = ("low", "medium", "high", "xhigh", "max")


def cli_cmd(engine: str, model: str = "", effort: str = "") -> list[str]:
    cmd = list(ENGINES[engine])
    m = (model or "").strip()
    ef = (effort or "").strip().lower()
    tail = ["--effort", ef] if (engine in ("claude_code", "anthropic") and ef in EFFORT_LEVELS) else []
    if not m:
        return [cmd[0]] + tail + cmd[1:]
    if engine == "codex":
        return cmd[:2] + ["-m", m] + cmd[2:]
    return [cmd[0], "--model", m] + tail + cmd[1:]


def cli_prompt(engine: str, cmd: list[str], prompt: str) -> tuple[list[str], str | None]:
    if engine in {"claude_code", "anthropic"}:
        return [x for x in cmd if x != "{prompt}"], prompt
    if engine == "codex":
        return [x.replace("{prompt}", "-") for x in cmd], prompt
    if engine == "antigravity":
        return list(cmd), json.dumps({"event": "user", "message": {"content": prompt}}, ensure_ascii=False) + "\n"
    return [x.replace("{prompt}", prompt) for x in cmd], None

DEFAULT_MODELS: dict[str, str] = {
    "anthropic": "claude-sonnet-5",
    "gemini": "gemini-3.6-flash",
    "openai": "gpt-5",
    "solar": "solar-pro2",
    "ollama": "llama3.1",
}

MODEL_CHOICES: dict[str, list[dict]] = {
    "anthropic": [
        {"id": "claude-opus-5", "label": "Claude Opus 5"},
        {"id": "claude-sonnet-5", "label": "Claude Sonnet 5 (권장)"},
        {"id": "claude-haiku-4-5-20251001", "label": "Claude Haiku 4.5 (간단한 작업)"},
    ],
    "gemini": [
        {"id": "gemini-3.6-flash", "label": "Gemini 3.6 Flash (권장)"},
        {"id": "gemini-3.5-flash", "label": "Gemini 3.5 Flash"},
        {"id": "gemini-2.5-pro", "label": "Gemini 2.5 Pro"},
    ],
}


REQUIRED_TIER: dict[str, str] = {
    "document": "top",
    "research": "top",
    "judge": "top",
    "quick": "mid",
    "label": "low",
}
_TIER_RANK = {"low": 0, "mid": 1, "top": 2}
_TIER_KO = {"top": "최상급", "mid": "중급", "low": "하급"}


def tier_of(engine: str, model: str = "") -> str:
    e = str(engine or "").lower()
    m = str(model or "").lower().replace("gemini", "")
    if e == "ollama":
        return "low"
    if e == "antigravity":
        if "opus" in m:
            return "top"
        return "low" if ("oss" in m or m.endswith("-low")) else "mid"
    if e in ("claude_code", "codex"):
        if "haiku" in m:
            return "low"
        return "mid" if "sonnet" in m else "top"
    if any(k in m for k in ("opus", "gpt-5", "o3", "o4", "pro", "solar-pro")):
        if "mini" in m or "nano" in m or "lite" in m:
            return "mid"
        return "top"
    if any(k in m for k in ("haiku", "nano", "lite", "mini", "flash-lite")):
        return "low"
    if any(k in m for k in ("sonnet", "flash", "solar", "mini")):
        return "mid"
    return "mid"


def upgrade_model(engine: str, model: str = "") -> str:
    e = str(engine or "")
    m = str(model or "")
    if tier_of(e, m) == "top":
        return m
    if e in ("claude_code",):
        return "opus"
    if e == "codex":
        return ""
    for c in MODEL_CHOICES.get(e, []):
        if tier_of(e, c["id"]) == "top":
            return c["id"]
    return m


def tier_warning(engine: str, model: str, task: str) -> str:
    need = REQUIRED_TIER.get(task, "mid")
    have = tier_of(engine, model)
    if _TIER_RANK[have] >= _TIER_RANK[need]:
        return ""
    shown = f"{engine}" + (f" {model}" if model else "")
    task_ko = {"document": "문서 작성", "research": "리서치", "judge": "판정",
               "quick": "즉답", "label": "라벨"}.get(task, task)
    return (f"{shown} 은 {_TIER_KO[have]} 모델입니다. {task_ko}에는 {_TIER_KO[need]} "
            f"모델(구독 Claude opus, GPT-5, Gemini Pro 등)을 권장합니다. 결과 품질이 낮을 수 있습니다.")


def tier_notice(engine: str, model: str, task: str) -> str:
    need = REQUIRED_TIER.get(task, "mid")
    have = tier_of(engine, model)
    if _TIER_RANK[have] >= _TIER_RANK[need]:
        return ""
    task_ko = {"document": "문서 작성", "research": "리서치", "judge": "판정",
               "quick": "즉답", "label": "라벨"}.get(task, task)
    return (f"{_TIER_KO[have]} 모델입니다. {task_ko}에는 {_TIER_KO[need]} "
            f"모델(Claude opus, GPT-5, Gemini Pro 등)을 권장합니다.")


def resolve_model(engine: str, model: str = "") -> str:
    return (model or "").strip() or DEFAULT_MODELS.get(engine, "")


_TEXT_EXCLUDE = ("image", "tts", "embedding", "aqa", "computer-use", "customtools")


def list_models(engine: str, api_key: str, timeout: int = 15) -> list[dict]:
    import httpx

    try:
        if engine == "gemini":
            r = httpx.get("https://generativelanguage.googleapis.com/v1beta/models",
                          params={"key": api_key, "pageSize": 200}, timeout=timeout)
            r.raise_for_status()
            out = []
            for m in r.json().get("models", []):
                if "generateContent" not in (m.get("supportedGenerationMethods") or []):
                    continue
                mid = str(m.get("name", "")).split("/")[-1]
                if not mid or any(x in mid for x in _TEXT_EXCLUDE):
                    continue
                out.append({"id": mid, "label": mid})
            return _sorted_models(out)
        if engine == "anthropic":
            r = httpx.get("https://api.anthropic.com/v1/models",
                          headers={"x-api-key": api_key,
                                   "anthropic-version": "2023-06-01"},
                          params={"limit": 200}, timeout=timeout)
            r.raise_for_status()
            return _sorted_models([{"id": m["id"],
                                    "label": m.get("display_name") or m["id"]}
                                   for m in r.json().get("data", [])])
        if engine in ("openai", "solar", "ollama"):
            from server.adapters.agent.api_runner import base_url
            headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
            r = httpx.get(base_url(engine).rstrip("/") + "/models",
                          headers=headers, timeout=timeout)
            r.raise_for_status()
            data = r.json().get("data") or r.json().get("models") or []
            out = []
            for m in data:
                mid = str(m.get("id") or m.get("name") or "").strip()
                if not mid or any(x in mid for x in _TEXT_EXCLUDE):
                    continue
                out.append({"id": mid, "label": mid})
            return _sorted_models(out)
    except Exception:
        return []
    return []


def _sorted_models(items: list[dict]) -> list[dict]:
    import re

    def key(m):
        mid = m["id"]
        family = 0 if mid.startswith(("gemini", "claude")) else 1
        small = 1 if any(x in mid for x in ("lite", "mini", "haiku")) else 0
        preview = 1 if ("preview" in mid or "exp" in mid) else 0
        nums = [int(x) for x in re.findall(r"\d+", mid.replace("-", "."))][:3]
        nums += [0] * (3 - len(nums))
        return (family, preview, small, [-n for n in nums], mid)

    return sorted(items, key=key)
