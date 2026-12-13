import json
from core.tool_catalog import parameters
from core.tool_results import ToolResult


def user(engine, text):
    if engine == "gemini":
        return {"role": "user", "parts": [{"text": text}]}
    return {"role": "user", "content": text}


def is_user_text(engine, msg) -> bool:
    if not isinstance(msg, dict) or msg.get("role") != "user":
        return False
    if engine == "gemini":
        parts = msg.get("parts") or []
        return bool(parts) and all("text" in pt for pt in parts if isinstance(pt, dict))
    c = msg.get("content")
    if isinstance(c, str):
        return True
    return bool(c) and all(isinstance(x, dict) and x.get("type") == "text" for x in c)


def _kind(engine, msg):
    if not isinstance(msg, dict):
        return ("?", "empty", 0)
    role = msg.get("role") or ""
    if engine == "gemini":
        parts = [pt for pt in (msg.get("parts") or []) if isinstance(pt, dict)]
        calls = sum(1 for pt in parts if "functionCall" in pt)
        resps = sum(1 for pt in parts if "functionResponse" in pt)
        side = "model" if role == "model" else "user"
        if resps:
            return (side, "result", resps)
        if calls:
            return (side, "call", calls)
        return (side, "text" if parts else "empty", len(parts))
    if engine == "anthropic":
        c = msg.get("content")
        side = "model" if role == "assistant" else "user"
        if isinstance(c, list):
            calls = sum(1 for b in c if isinstance(b, dict) and b.get("type") == "tool_use")
            resps = sum(1 for b in c if isinstance(b, dict) and b.get("type") == "tool_result")
            if resps:
                return (side, "result", resps)
            if calls:
                return (side, "call", calls)
            return (side, "text" if c else "empty", len(c))
        return (side, "text" if c else "empty", 1 if c else 0)
    if role == "tool":
        return ("user", "result", 1)
    side = "model" if role == "assistant" else "user"
    if msg.get("tool_calls"):
        return (side, "call", len(msg["tool_calls"]))
    return (side, "text" if msg.get("content") else "empty", 1 if msg.get("content") else 0)


def describe(engine, messages) -> str:
    out = []
    for m in messages:
        side, kind, n = _kind(engine, m)
        out.append(("M" if side == "model" else "U") + "(" + kind + (f":{n}" if kind in ("call", "result") else "") + ")")
    return " ".join(out)


def sequence_problems(engine, messages) -> list[str]:
    kinds = [_kind(engine, m) for m in messages]
    probs = []
    if not kinds:
        return ["빈 대화"]
    if kinds[0] != ("user", "text", kinds[0][2]) or kinds[0][1] != "text":
        probs.append(f"첫 턴이 사용자 글이 아님: {kinds[0][0]}/{kinds[0][1]}")
    for i in range(1, len(kinds)):
        prev, cur = kinds[i - 1], kinds[i]
        if prev[0] == "model" and cur[0] == "model":
            probs.append(f"{i}: 모델 턴 연속")
        if cur[1] == "result" and not (prev[0] == "model" and prev[1] == "call" and
                                       (engine not in ("gemini", "anthropic") or prev[2] == cur[2])):
            probs.append(f"{i}: 도구 결과 앞에 맞는 호출 턴 없음")
        if cur[0] == "model" and cur[1] == "call" and not (prev[0] == "user" and prev[1] in ("text", "result")):
            probs.append(f"{i}: 호출 턴 앞이 사용자 글·도구 결과가 아님")
        if cur[0] == "model" and cur[1] == "empty":
            probs.append(f"{i}: 빈 모델 턴")
    return probs


_GEMINI_DROP = {"additionalProperties", "$schema", "$id", "$ref", "definitions", "$defs",
                "patternProperties", "const", "examples", "unevaluatedProperties"}


def gemini_schema(schema):
    if isinstance(schema, dict):
        return {k: gemini_schema(v) for k, v in schema.items() if k not in _GEMINI_DROP}
    if isinstance(schema, list):
        return [gemini_schema(v) for v in schema]
    return schema


def request(engine, model, key, system, messages, tools, base):
    defs = [{"name": t["name"], "description": t["description"],
             "parameters": parameters(t)} for t in tools]
    headers = {"Content-Type": "application/json"}
    if engine == "anthropic":
        headers.update({"x-api-key": key, "anthropic-version": "2023-06-01"})
        return "https://api.anthropic.com/v1/messages", headers, {
            "model": model, "max_tokens": 8192,
            "system": [{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}] if system else [],
            "messages": messages, "tools": [{"name": d["name"],
                "description": d["description"], "input_schema": d["parameters"]} for d in defs]}
    if engine == "gemini":
        headers["x-goog-api-key"] = key
        return (f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
                headers, {"contents": messages,
                    "systemInstruction": {"parts": [{"text": system}]},
                    "tools": [{"functionDeclarations": [{**d, "parameters": gemini_schema(d["parameters"])}
                                                        for d in defs]}]})
    if key:
        headers["Authorization"] = f"Bearer {key}"
    return base.rstrip("/") + "/chat/completions", headers, {
        "model": model, "messages": [{"role": "system", "content": system}] + messages,
        "tools": [{"type": "function", "function": d} for d in defs]}


def cache_usage(engine, data):
    if engine == "anthropic":
        u = data.get("usage") or {}
        return {"cache_read": int(u.get("cache_read_input_tokens") or 0),
                "cache_write": int(u.get("cache_creation_input_tokens") or 0)}
    if engine == "gemini":
        return {"cache_read": int((data.get("usageMetadata") or {}).get("cachedContentTokenCount") or 0), "cache_write": 0}
    return {"cache_read": int(((data.get("usage") or {}).get("prompt_tokens_details") or {}).get("cached_tokens") or 0), "cache_write": 0}


def response(engine, data):
    if engine == "anthropic":
        blocks = data.get("content") or []
        msg = {"role": "assistant", "content": blocks}
        calls = [{"id": b["id"], "name": b["name"], "args": b.get("input") or {}}
                 for b in blocks if b.get("type") == "tool_use"]
        return msg, "\n".join(b.get("text", "") for b in blocks if b.get("type") == "text"), calls, data.get("stop_reason")
    if engine == "gemini":
        cand = (data.get("candidates") or [{}])[0]
        msg = cand.get("content") or {"role": "model", "parts": []}
        parts = msg.get("parts") or []
        calls = [{"id": str(i), "name": p["functionCall"]["name"],
                  "args": p["functionCall"].get("args") or {}}
                 for i, p in enumerate(parts) if "functionCall" in p]
        return msg, "\n".join(p.get("text", "") for p in parts), calls, cand.get("finishReason")
    choice = (data.get("choices") or [{}])[0]
    msg = choice.get("message") or {"role": "assistant", "content": ""}
    calls = []
    for call in msg.get("tool_calls") or []:
        fn = call.get("function") or {}
        try:
            args = json.loads(fn.get("arguments") or "{}")
        except (ValueError, TypeError):
            args = None
        calls.append({"id": call["id"], "name": fn.get("name", ""), "args": args})
    return msg, msg.get("content") or "", calls, choice.get("finish_reason")


def results(engine, calls, outputs: list[ToolResult]):
    if engine == "anthropic":
        return [{"role": "user", "content": [{"type": "tool_result", "tool_use_id": c["id"],
                    "content": out.content, "is_error": out.is_error}
                    for c, out in zip(calls, outputs)]}]
    if engine == "gemini":
        return [{"role": "user", "parts": [{"functionResponse": {"name": c["name"],
                    "response": {"error" if out.is_error else "result": out.content}}}
                    for c, out in zip(calls, outputs)]}]
    return [{"role": "tool", "tool_call_id": c["id"],
             "content": json.dumps({"error": out.content}, ensure_ascii=False) if out.is_error else out.content}
            for c, out in zip(calls, outputs)]
