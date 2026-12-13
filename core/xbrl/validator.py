from __future__ import annotations

import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

from core.xbrl.models import MappingRow, TBRow

ACCOUNTING_IDENTITIES = [
    ("Assets", ["Liabilities", "Equity"], "자산총계 = 부채총계 + 자본총계"),
]


@dataclass
class RollupIssue:
    element: str
    label: str
    expected: int
    actual: int

    def __str__(self) -> str:
        diff = self.actual - self.expected
        return (f"[불일치] {self.label} ({self.element}): "
                f"보고값 {self.expected:,} vs 하위합계 {self.actual:,} (차이 {diff:+,})")


def _amounts_by_element(tb: list[TBRow], mapping: dict[str, MappingRow],
                        which: str) -> dict[str, int]:
    out: dict[str, int] = {}
    for row in tb:
        m = mapping.get(row.account_code)
        if m is None or not m.element:
            continue
        amount = row.amount_current if which == "current" else (row.amount_prior or 0)
        if which == "prior" and row.amount_prior is None:
            continue
        out[m.element] = out.get(m.element, 0) + m.sign * amount
    return out


def check_rollups(tb: list[TBRow], mapping: dict[str, MappingRow],
                  which: str = "current") -> list[RollupIssue]:
    amounts = _amounts_by_element(tb, mapping, which)
    labels = {m.element: m.account_name for m in mapping.values()}
    issues: list[RollupIssue] = []

    children: dict[str, set[str]] = {}
    for m in mapping.values():
        if m.parent_element and m.element:
            children.setdefault(m.parent_element, set()).add(m.element)

    for parent, kids in children.items():
        if parent not in amounts:
            continue
        subtotal = sum(amounts.get(k, 0) for k in kids)
        if subtotal != amounts[parent]:
            issues.append(RollupIssue(parent, labels.get(parent, parent),
                                      amounts[parent], subtotal))

    for total, parts, desc in ACCOUNTING_IDENTITIES:
        if total not in amounts:
            continue
        rhs = sum(amounts.get(p, 0) for p in parts)
        if rhs != amounts[total]:
            issues.append(RollupIssue(total, desc, amounts[total], rhs))

    return issues


def arelle_available() -> bool:
    return shutil.which("arelleCmdLine") is not None


def validate_with_arelle(instance_path: str | Path) -> tuple[bool, str]:
    if not arelle_available():
        return False, "arelleCmdLine 미설치 — 'pip install arelle-release' 후 재시도"
    proc = subprocess.run(
        ["arelleCmdLine", "--file", str(instance_path), "--validate"],
        capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=300,
    )
    ok = proc.returncode == 0 and "[error]" not in proc.stdout.lower()
    return ok, proc.stdout + proc.stderr
