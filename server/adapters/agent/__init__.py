from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol


@dataclass
class AgentJob:
    tid: str
    instructions: str
    workspace: str
    context: str = ""
    files_root: str = ""
    policy: str = ""
    resume_instructions: str | None = None
    collaboration_id: str = ""
    question: str = ""

    def __post_init__(self):
        if self.policy and self.question:
            from core.planning import select_policy
            self.policy = select_policy(self.policy, self.question)


@dataclass
class FireResult:
    fired: bool
    reason: str = ""
    log_path: str | None = None
    session_id: str | None = None
    summary: str = ""


class AgentRunner(Protocol):
    def fire(self, job: AgentJob) -> FireResult: ...
