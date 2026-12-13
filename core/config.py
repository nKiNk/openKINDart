from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

import yaml

from core.runtime import home


@dataclass
class Settings:
    runner: str = "local"
    engine: str = "claude_code"
    workspace: str = ""
    storage: str = "local"
    auth: str = "none"
    allowed_domain: str = ""
    xbrl_taxonomy_dir: str = ""
    model: str = ""
    extraction_model: str = ""
    jev_enabled: bool = False
    effort: str = ""
    company: dict = field(default_factory=dict)

    @classmethod
    def load(cls) -> "Settings":
        h = home()
        cfg = {}
        comp = {}
        try:
            cfg = yaml.safe_load((h / "kindart.yaml").read_text(encoding="utf-8")) or {}
        except FileNotFoundError:
            pass
        try:
            comp = yaml.safe_load((h / "company.yaml").read_text(encoding="utf-8")) or {}
        except FileNotFoundError:
            pass
        workspace = str(cfg.get("workspace") or "") or str(h / "workspace")
        return cls(runner=str(cfg.get("runner", "local")),
                   engine=str(cfg.get("engine", "claude_code")),
                   workspace=workspace,
                   storage=str(cfg.get("storage", "local")),
                   auth=str(cfg.get("auth", "none")),
                   allowed_domain=str(cfg.get("allowed_domain", "") or ""),
                   xbrl_taxonomy_dir=str(cfg.get("xbrl_taxonomy_dir", "") or ""),
                   model=str(cfg.get("model", "") or ""),
                   extraction_model=str(cfg.get("extraction_model", "") or ""),
                   jev_enabled=cfg.get("jev_enabled") is True,
                   effort=str(cfg.get("effort", "") or ""),
                   company=comp)
