from __future__ import annotations

import xml.etree.ElementTree as ET
import re
from dataclasses import dataclass, field
from pathlib import Path

XBRLI = "{http://www.xbrl.org/2003/instance}"
XBRLDI = "{http://xbrl.org/2006/xbrldi}"
XML_LANG = "{http://www.w3.org/XML/1998/namespace}lang"

KNOWN_PREFIXES = {
    "https://xbrl.ifrs.org/taxonomy/2024-03-27/ifrs-full": "ifrs-full",
    "http://dart.fss.or.kr/taxonomy/2026-01-31/ifrs/dart": "dart",
    "http://dart.fss.or.kr/taxonomy/2026-01-31/ifrs/dart-gcd": "dart-gcd",
    "http://xbrl.ifrs.org/taxonomy/2021-03-24/ifrs-full": "ifrs-full",
    "http://dart.fss.or.kr/taxonomy/2024-06-30/ifrs/dart": "dart",
    "http://dart.fss.or.kr/taxonomy/2024-06-30/ifrs/dart-gcd": "dart-gcd",
}

_FAMILY_PREFIXES = [
    (re.compile(r"^https?://xbrl\.ifrs\.org/taxonomy/\d{4}-\d{2}-\d{2}/ifrs-full$"),
     "ifrs-full"),
    (re.compile(r"^https?://dart\.fss\.or\.kr/taxonomy/\d{4}-\d{2}-\d{2}/ifrs/dart$"),
     "dart"),
    (re.compile(r"^https?://dart\.fss\.or\.kr/taxonomy/\d{4}-\d{2}-\d{2}/ifrs/dart-gcd$"),
     "dart-gcd"),
]


def _prefix_of(uri: str) -> str | None:
    p = KNOWN_PREFIXES.get(uri)
    if p:
        return p
    for rx, prefix in _FAMILY_PREFIXES:
        if rx.match(uri or ""):
            return prefix
    return None


@dataclass(frozen=True)
class ParsedFact:
    concept: str
    local_name: str
    context_ref: str
    unit_ref: str | None
    value: str
    decimals: str | None
    ctx_signature: tuple | None
    unit_signature: tuple | None
    lang: str | None = None

    @property
    def signature(self) -> tuple:
        return (self.concept, self.ctx_signature, self.unit_signature, self.lang)


@dataclass
class Issue:
    code: str
    level: str
    message: str

    def __str__(self) -> str:
        return f"[{self.level.upper()}] {self.code}: {self.message}"


@dataclass
class Inventory:
    facts: list[ParsedFact] = field(default_factory=list)
    contexts: dict[str, tuple] = field(default_factory=dict)
    units: dict[str, tuple] = field(default_factory=dict)


def _qname_display(tag: str) -> tuple[str, str]:
    if tag.startswith("{"):
        uri, _, local = tag[1:].partition("}")
        prefix = _prefix_of(uri)
        return (f"{prefix}:{local}" if prefix else tag, local)
    return tag, tag


def _context_signature(ctx: ET.Element) -> tuple:
    ident = ctx.find(f"{XBRLI}entity/{XBRLI}identifier")
    entity = ((ident.get("scheme", ""), (ident.text or "").strip())
              if ident is not None else ("", ""))
    period = ctx.find(f"{XBRLI}period")
    instant = period.find(f"{XBRLI}instant") if period is not None else None
    if instant is not None:
        per = ("I", (instant.text or "").strip())
    else:
        start = period.findtext(f"{XBRLI}startDate", "").strip()
        end = period.findtext(f"{XBRLI}endDate", "").strip()
        per = ("D", start, end)
    dims = tuple(sorted(
        (m.get("dimension", ""), (m.text or "").strip())
        for m in ctx.iter(f"{XBRLDI}explicitMember")))
    return (entity, per, dims)


def parse_instance(path: str | Path) -> Inventory:
    root = ET.parse(path).getroot()
    inv = Inventory()
    for el in root:
        if el.tag == f"{XBRLI}context":
            inv.contexts[el.get("id", "")] = _context_signature(el)
        elif el.tag == f"{XBRLI}unit":
            measures = tuple(sorted((m.text or "").strip()
                                    for m in el.iter(f"{XBRLI}measure")))
            inv.units[el.get("id", "")] = measures
    for el in root:
        cref = el.get("contextRef")
        if cref is None:
            continue
        concept, local = _qname_display(el.tag)
        uref = el.get("unitRef")
        inv.facts.append(ParsedFact(
            concept=concept, local_name=local, context_ref=cref, unit_ref=uref,
            value=(el.text or "").strip(), decimals=el.get("decimals"),
            ctx_signature=inv.contexts.get(cref),
            unit_signature=inv.units.get(uref) if uref else (),
            lang=el.get(XML_LANG),
        ))
    return inv


_IDENTITY_ELEMENTS = {"Assets", "CurrentAssets", "NoncurrentAssets",
                      "Liabilities", "Equity"}


def _identity_checks(inv: Inventory) -> list[Issue]:
    by_ctx: dict[tuple, dict[str, int]] = {}
    for f in inv.facts:
        if f.local_name not in _IDENTITY_ELEMENTS or f.ctx_signature is None:
            continue
        dims = f.ctx_signature[2]
        extra = [d for d, _ in dims
                 if not d.endswith("ConsolidatedAndSeparateFinancialStatementsAxis")]
        if extra:
            continue
        try:
            value = int(f.value)
        except ValueError:
            continue
        by_ctx.setdefault(f.ctx_signature, {})[f.local_name] = value

    issues: list[Issue] = []
    for sig, vals in by_ctx.items():
        where = f"기간 {sig[1]}"
        if {"Assets", "CurrentAssets", "NoncurrentAssets"} <= vals.keys():
            lhs, rhs = vals["Assets"], vals["CurrentAssets"] + vals["NoncurrentAssets"]
            if lhs != rhs:
                issues.append(Issue("IDENTITY", "error",
                    f"{where}: 자산({lhs:,}) ≠ 유동+비유동({rhs:,}) 차이 {rhs - lhs:+,}"))
        if {"Assets", "Liabilities", "Equity"} <= vals.keys():
            lhs, rhs = vals["Assets"], vals["Liabilities"] + vals["Equity"]
            if lhs != rhs:
                issues.append(Issue("IDENTITY", "warning",
                    f"{where}: 자산({lhs:,}) ≠ 부채+자본({rhs:,}) 차이 {rhs - lhs:+,}"
                    " — 마감 전 시산표라면 당기순손익과 일치 시 정상"))
    return issues


def check_instance(path: str | Path,
                   declared: set[str] | None = None) -> tuple[Inventory, list[Issue]]:
    inv = parse_instance(path)
    issues: list[Issue] = []

    for f in inv.facts:
        if f.ctx_signature is None:
            issues.append(Issue("DANGLING_CONTEXT", "error",
                                f"{f.concept}: contextRef '{f.context_ref}' 미정의"))
        if f.unit_ref and f.unit_ref not in inv.units:
            issues.append(Issue("DANGLING_UNIT", "error",
                                f"{f.concept}: unitRef '{f.unit_ref}' 미정의"))

    groups: dict[tuple, list[ParsedFact]] = {}
    for f in inv.facts:
        if f.ctx_signature is not None:
            groups.setdefault(f.signature, []).append(f)
    for sig, facts in groups.items():
        if len(facts) < 2:
            continue
        values = {f.value for f in facts}
        if len(values) > 1:
            issues.append(Issue("DUP_INCONSISTENT", "error",
                f"{facts[0].concept}: 동일 signature 에 상이한 값 {sorted(values)}"))
        else:
            issues.append(Issue("DUP_CONSISTENT", "warning",
                f"{facts[0].concept}: 동일 signature·동일 값 duplicate {len(facts)}건"))

    if declared is not None:
        seen: set[str] = set()
        for f in inv.facts:
            if f.concept.startswith("{"):
                continue
            if f.local_name not in declared and f.local_name not in seen:
                seen.add(f.local_name)
                issues.append(Issue("UNDECLARED", "error",
                                    f"택소노미에 선언되지 않은 원소: {f.concept}"))

    issues.extend(_identity_checks(inv))
    return inv, issues
