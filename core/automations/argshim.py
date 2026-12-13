from __future__ import annotations

import ast
import sys


def _lit(node):
    try:
        return ast.literal_eval(node)
    except Exception:
        return None


def analyze(code: str) -> list[dict] | None:
    tree = ast.parse(code)
    if any(isinstance(n, ast.Attribute) and n.attr == "add_subparsers" for n in ast.walk(tree)):
        raise ValueError("하위 명령이 있는 스크립트는 대표 실행기를 분리하세요.")
    out, seen = [], set()
    for n in ast.walk(tree):
        if not (isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
                and n.func.attr == "add_argument"):
            continue
        flags = [_lit(a) for a in n.args]
        if not flags or not all(isinstance(f, str) for f in flags):
            raise ValueError("동적으로 만든 인자는 자동 승격할 수 없습니다.")
        kw = {k.arg: k.value for k in n.keywords}
        flag = next((f for f in flags if f.startswith("--")), flags[0])
        positional = not flag.startswith("-")
        key = str(_lit(kw.get("dest")) or flag.lstrip("-").replace("-", "_")).upper()
        if key in seen:
            raise ValueError(f"인자 이름이 겹칩니다: {key}. 대표 실행기의 인자를 구분하세요.")
        seen.add(key)
        action = _lit(kw.get("action")) or "store"
        if action not in {"store", "store_true", "store_false"}:
            raise ValueError(f"지원하지 않는 인자 동작: {flag} ({action})")
        typ = kw.get("type")
        typ = typ.id if isinstance(typ, ast.Name) else ("str" if typ is None else "unsupported")
        if typ not in {"str", "int", "float"}:
            raise ValueError(f"인자 {flag}의 자료형을 확인해야 합니다.")
        default = _lit(kw.get("default"))
        if "default" in kw and default is None and not isinstance(kw["default"], ast.Constant):
            raise ValueError(f"인자 {flag}의 기본값이 동적으로 계산됩니다. 명시적인 값으로 바꾸세요.")
        if action != "store" and default is None:
            default = action == "store_false"
        if action != "store" and default != (action == "store_false"):
            raise ValueError(f"{flag}: 기본값을 반전할 수 없는 불리언 동작입니다.")
        nargs = _lit(kw.get("nargs"))
        if nargs not in (None, "?", "*", "+") and not isinstance(nargs, int):
            raise ValueError(f"인자 {flag}의 개수를 확인해야 합니다.")
        choices = _lit(kw.get("choices"))
        if "choices" in kw and not isinstance(choices, (list, tuple)):
            raise ValueError(f"인자 {flag}의 선택지가 동적입니다.")
        out.append({"flag": "" if positional else flag, "key": key,
                    "positional": positional, "action": action, "nargs": nargs,
                    "type": "bool" if action != "store" else typ,
                    "choices": list(choices) if choices is not None else None,
                    "required": bool(_lit(kw.get("required"))) or (positional and nargs not in ("?", "*")),
                    "default": default, "help": str(_lit(kw.get("help")) or "")})
    return out or None


def _third_party(code: str) -> list[str]:
    try:
        tree = ast.parse(code)
    except SyntaxError:
        return []
    std = getattr(sys, "stdlib_module_names", frozenset())
    names = set()
    for n in ast.walk(tree):
        if isinstance(n, ast.Import):
            names.update(a.name.split(".")[0] for a in n.names)
        elif isinstance(n, ast.ImportFrom) and n.module and n.level == 0:
            names.add(n.module.split(".")[0])
    return sorted(m for m in names if m not in std)


def _insert_at(code: str) -> int:
    line = 0
    lines = code.splitlines()
    while line < len(lines) and lines[line].lstrip().startswith("#"):
        line += 1
    try:
        tree = ast.parse(code)
    except SyntaxError:
        return line
    body = tree.body
    i = 0
    if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant) \
            and isinstance(body[0].value.value, str):
        line = max(line, body[0].end_lineno or 0)
        i = 1
    while i < len(body) and isinstance(body[i], ast.ImportFrom) \
            and body[i].module == "__future__":
        line = max(line, body[i].end_lineno or 0)
        i += 1
    return line


def convert(script_name: str, code: str) -> dict | None:
    spec = analyze(code)
    if not spec:
        return None
    import json
    shim = ("import os as _os, sys as _sys, json as _json, shlex as _shlex\n"
            + "_ARGS = " + repr(spec) + "\n"
            + '_sys.argv = [_sys.argv[0] if _sys.argv else "runner"]\n'
            + 'for _a in _ARGS:\n'
            + '    _v = _os.environ.get("KINDART_PARAM_" + _a["key"])\n'
            + '    if _v is None or _v == "": continue\n'
            + '    if _a["action"] != "store":\n'
            + '        _on = _v.lower() in ("true", "1", "예")\n'
            + '        if _on != bool(_a["default"]): _sys.argv.append(_a["flag"])\n'
            + '    else:\n'
            + '        if _a["flag"]: _sys.argv.append(_a["flag"])\n'
            + '        if _a["nargs"] not in (None, "?"):\n'
            + '            _values = _json.loads(_v) if _v.startswith("[") else _shlex.split(_v)\n'
            + '            _sys.argv.extend(str(_x) for _x in _values)\n'
            + '        elif _a["flag"].startswith("--") and _v.startswith("-"):\n'
            + '            _sys.argv[-1] = _a["flag"] + "=" + _v\n'
            + '        else: _sys.argv.append(_v)\n\n')
    params = [{**a, "label": a["help"].split(".")[0][:40] or a["key"].lower(),
               "default": (json.dumps(a["default"], ensure_ascii=False)
                           if isinstance(a["default"], (list, bool)) else
                           "" if a["default"] is None else str(a["default"]))}
              for a in spec]
    pkgs = _third_party(code)
    notes = "원본 코드를 그대로 둔 채 인자만 밖으로 뺐습니다. 비운 인자는 넘기지 않습니다."
    if pkgs:
        notes += " 필요 패키지: " + ", ".join(pkgs)
    cut = _insert_at(code)
    lines = code.splitlines(keepends=True)
    merged = "".join(lines[:cut]) + ("\n" if cut else "") + shim + "".join(lines[cut:])
    return {"params": params, "code": merged, "notes": notes}
