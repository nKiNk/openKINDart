from __future__ import annotations

import json
import time
from pathlib import Path

from . import AgentJob, FireResult


class NullRunner:
    def __init__(self, queue_dir: str | Path):
        self.queue_dir = Path(queue_dir)
        self.queue_dir.mkdir(parents=True, exist_ok=True)

    def fire(self, job: AgentJob) -> FireResult:
        item = {"tid": job.tid, "workspace": job.workspace, "instructions": job.instructions,
                "context": job.context, "queued_at": time.strftime("%Y-%m-%dT%H:%M:%S")}
        path = self.queue_dir / f"{time.time_ns()}_{job.tid}.json"
        path.write_text(json.dumps(item, ensure_ascii=False, indent=1), encoding="utf-8")
        return FireResult(fired=False, reason="none 모드 — 큐에 적재됨(대기 중 지시)",
                          log_path=str(path))

    def pending(self) -> list[dict]:
        out = []
        for p in sorted(self.queue_dir.glob("*.json")):
            try:
                out.append(json.loads(p.read_text(encoding="utf-8")))
            except Exception:
                continue
        return out
