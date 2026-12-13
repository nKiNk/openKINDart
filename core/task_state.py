import json
from pathlib import Path
import threading
import time
import uuid

from core.tool_results import ToolResult

from core.evidence import canonical, digest
from core.fsatomic import write_text

_LOCK = threading.RLock()

READ_TOOLS = ("read_file", "dart_get_document", "dart_get_section")


def read_key(name, args):
    args = {k: v for k, v in dict(args or {}).items() if k != "refresh"}
    return (name + " " + json.dumps(args, ensure_ascii=False, sort_keys=True))[:240]


class TaskState:
    def __init__(self, workspace, tid="", request=None):
        self.workspace = Path(workspace).resolve()
        self.root = self.workspace / ".agent-state" / digest(str(tid))[:20]
        if not self.root.resolve().is_relative_to(self.workspace):
            raise ValueError("작업 상태 경로 탈출 금지")
        self.pointer = self.root / "current.json"
        if not self.pointer.resolve().is_relative_to(self.workspace):
            raise ValueError("작업 상태 포인터 경로 탈출 금지")
        with _LOCK:
            current = json.loads(self.pointer.read_text()) if self.pointer.is_file() else None
            identity = digest(request) if request is not None else (current or {}).get("request_id")
            identity = identity or digest("")
            self.path = self.root / identity / "state.json"
            if not self.path.resolve().is_relative_to(self.workspace):
                raise ValueError("작업 상태 경로 탈출 금지")
            if not self.path.is_file():
                previous = {}
                if current and current.get('request_id'):
                    previous_path = self.root / current['request_id'] / 'state.json'
                    if previous_path.is_file():
                        previous = json.loads(previous_path.read_text(encoding='utf-8'))
                write_text(self.path, canonical({"request_id": identity, "request": request or "",
                    "steps": previous.get('steps', []), "decisions": previous.get('decisions', []),
                    "unresolved": previous.get('unresolved', []), "requirements": previous.get('requirements', []),
                    "status": "running"}))
            write_text(self.pointer, canonical({"request_id": identity}))

    def read(self):
        return json.loads(self.path.read_text(encoding="utf-8"))

    def update(self, **patch):
        if set(patch) - {"decisions", "unresolved", "requirements"}:
            raise ValueError("수정 가능한 상태는 requirements, decisions, unresolved입니다")
        for value in patch.values():
            if not isinstance(value, list) or len(value) > 30 or any(not isinstance(x, str) or len(x) > 600 for x in value):
                raise ValueError("상태 항목은 600자 이하 문자열 30개까지입니다")
        with _LOCK:
            state = self.read()
            state.update(patch)
            write_text(self.path, canonical(state))

    def record(self, name, args, output: ToolResult, seconds):
        with _LOCK:
            state = self.read()
            ident = uuid.uuid4().hex
            result_path = self.path.parent / (ident + ".json")
            write_text(result_path, canonical({"tool": name, "args": args, "output": output.content, "is_error": output.is_error}))
            try:
                data = json.loads(output.content)
            except (ValueError, TypeError):
                data = {}
            if not isinstance(data, dict):
                data = {}
            failed = output.is_error
            state["steps"].append({"tool": name, "status": "failed" if failed else "returned",
                "fingerprint": digest(canonical({"tool": name, "args": args, "output": output.content})),
                "result": str(result_path.relative_to(self.workspace)), "seconds": seconds,
                "path": args.get("path", ""), "sha256": data.get("sha256", ""),
                "directory": data.get("directory", ""), "preview": output.content[:1200 if name == 'submit_plan' else 300],
                **({"read": read_key(name, args)} if name in READ_TOOLS and not failed else {})})
            write_text(self.path, canonical(state))

    def context(self):
        state = self.read()
        plans = [s for s in state['steps'] if s['tool'] == 'submit_plan']
        return canonical({"state_file": str(self.path.relative_to(self.workspace)),
            "requirements": state["requirements"], "decisions": state["decisions"],
            "unresolved": state["unresolved"], "steps_total": len(state["steps"]),
            "recent_steps": state["steps"][-12:],
            "latest_plan_review": plans[-1] if plans else None,
            "already_read": self.already_read()[-60:],
            "instruction": "과거 도구 결과는 위 파일로 복원 가능. returned는 업무 검증 완료를 뜻하지 않음. 완료된 쓰기를 무조건 반복하지 말 것. "
                           "already_read는 이미 읽은 원문·파일 범위다. 그 값은 decisions에 있으니 같은 범위를 다시 읽지 말 것."})

    def already_read(self):
        seen, out = set(), []
        for step in self.read()["steps"]:
            key = step.get("read")
            if key and key not in seen:
                seen.add(key); out.append(key)
        return out

    def fit(self, patch):
        out = {}
        for key, value in dict(patch).items():
            if key not in ("requirements", "decisions", "unresolved"):
                out[key] = value
                continue
            items = value if isinstance(value, list) else ([value] if value else [])
            pieces = []
            for item in items:
                text = item if isinstance(item, str) else json.dumps(item, ensure_ascii=False)
                pieces.extend(_split_item(text, 600))
            if len(pieces) > 30:
                rest = pieces[29:]
                spill = self.path.parent / (key + "-" + uuid.uuid4().hex[:8] + ".json")
                write_text(spill, canonical(rest))
                pieces = pieces[:29] + [f"나머지 {len(rest)}항목은 {spill.relative_to(self.workspace)} 에 있음"]
            out[key] = pieces
        return out

    def checkpoint(self, patch):
        if set(patch) != {'requirements', 'decisions', 'unresolved'} or not patch['requirements'] \
                or not any(str(x).strip() for x in patch['requirements']):
            raise ValueError('작업 상태에는 목표·판단·미해결 세 배열과 비어 있지 않은 목표가 필요합니다')
        with _LOCK:
            previous = self.read()
            self.update(**patch)
            write_text(self.path.parent / ('checkpoint-' + uuid.uuid4().hex + '.json'), canonical(previous))

    def event(self, value):
        with _LOCK:
            path = self.path.parent / "trace.jsonl"
            with path.open("a", encoding="utf-8") as stream:
                stream.write(canonical({"at": time.time(), **value}) + "\n")

    def finish(self, ok, summary):
        with _LOCK:
            state = self.read()
            state.update(status="completed" if ok else "stopped", summary=summary)
            write_text(self.path, canonical(state))


def _split_item(text: str, limit: int) -> list[str]:
    text = str(text)
    if len(text) <= limit:
        return [text]
    out, rest = [], text
    while len(rest) > limit:
        cut = max(rest.rfind(sep, 0, limit) for sep in ("\n", ". ", "다. ", "; ", ", "))
        cut = cut + 1 if cut >= limit // 3 else limit
        out.append(rest[:cut].rstrip())
        rest = rest[cut:].lstrip()
    if rest:
        out.append(rest)
    return out
