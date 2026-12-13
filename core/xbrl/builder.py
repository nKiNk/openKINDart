from __future__ import annotations

import xml.etree.ElementTree as ET
from pathlib import Path

from core.xbrl.models import Entity, Fact, MappingRow, Period, TBRow

NS = {
    "xbrli": "http://www.xbrl.org/2003/instance",
    "link": "http://www.xbrl.org/2003/linkbase",
    "xlink": "http://www.w3.org/1999/xlink",
    "iso4217": "http://www.xbrl.org/2003/iso4217",
    "ifrs-full": "http://xbrl.ifrs.org/taxonomy/2021-03-24/ifrs-full",
    "dart": "http://dart.fss.or.kr/taxonomy/2024-06-30/ifrs/dart",
    "dart-gcd": "http://dart.fss.or.kr/taxonomy/2024-06-30/ifrs/dart-gcd",
    "xbrldi": "http://xbrl.org/2006/xbrldi",
}

FS_TYPE_DIMENSION = {
    "separate": ("ifrs-full:ConsolidatedAndSeparateFinancialStatementsAxis",
                 "ifrs-full:SeparateMember"),
    "consolidated": ("ifrs-full:ConsolidatedAndSeparateFinancialStatementsAxis",
                     "ifrs-full:ConsolidatedMember"),
}


class BuildError(ValueError):
    pass


def _context_id(period: Period, period_type: str) -> str:
    return f"{period.label}_{'I' if period_type == 'instant' else 'D'}"


def collect_facts(
    tb: list[TBRow],
    mapping: dict[str, MappingRow],
    periods: dict[str, Period],
    unit_id: str = "KRW",
) -> tuple[list[Fact], list[str]]:
    aggregated: dict[tuple[str, str], int] = {}
    warnings: list[str] = []
    for row in tb:
        m = mapping.get(row.account_code)
        if m is None:
            warnings.append(f"매핑 없음 → 건너뜀: [{row.account_code}] {row.account_name}")
            continue
        if not m.element:
            continue
        pairs = [("current", row.amount_current)]
        if row.amount_prior is not None and periods.get("prior") is not None:
            pairs.append(("prior", row.amount_prior))
        for key, amount in pairs:
            period = periods[key]
            cid = _context_id(period, m.period_type)
            k = (m.qname, cid)
            aggregated[k] = aggregated.get(k, 0) + m.sign * amount
    facts = [Fact(qname=q, context_id=c, unit_id=unit_id, value=v)
             for (q, c), v in aggregated.items()]
    if not facts:
        raise BuildError("생성된 fact 가 없습니다 — 매핑표와 시산표의 계정코드를 확인하세요")
    return facts, warnings


def build_instance(
    entity: Entity,
    facts: list[Fact],
    periods: dict[str, Period],
    unit_id: str = "KRW",
    dimensions: list[tuple[str, str]] = (),
    extra_contexts: list = (),
) -> ET.ElementTree:
    for prefix, uri in NS.items():
        ET.register_namespace(prefix, uri)

    root = ET.Element(f"{{{NS['xbrli']}}}xbrl")

    if entity.schema_ref:
        schema_ref = ET.SubElement(root, f"{{{NS['link']}}}schemaRef")
        schema_ref.set(f"{{{NS['xlink']}}}type", "simple")
        schema_ref.set(f"{{{NS['xlink']}}}href", entity.schema_ref)

    def emit_context(cid: str, period: Period, period_type: str,
                     dims: tuple[tuple[str, str], ...]) -> None:
        ctx = ET.SubElement(root, f"{{{NS['xbrli']}}}context", id=cid)
        ent = ET.SubElement(ctx, f"{{{NS['xbrli']}}}entity")
        ident = ET.SubElement(ent, f"{{{NS['xbrli']}}}identifier",
                              scheme=entity.identifier_scheme)
        ident.text = entity.corp_code
        all_dims = tuple(dimensions) + dims
        if all_dims:
            seg = ET.SubElement(ent, f"{{{NS['xbrli']}}}segment")
            for axis, member in all_dims:
                dim = ET.SubElement(seg, f"{{{NS['xbrldi']}}}explicitMember",
                                    dimension=axis)
                dim.text = member
        per = ET.SubElement(ctx, f"{{{NS['xbrli']}}}period")
        if period_type == "instant":
            ET.SubElement(per, f"{{{NS['xbrli']}}}instant").text = period.instant_date
        else:
            ET.SubElement(per, f"{{{NS['xbrli']}}}startDate").text = period.start
            ET.SubElement(per, f"{{{NS['xbrli']}}}endDate").text = period.end

    used_context_ids = {f.context_id for f in facts}
    for key in ("current", "prior"):
        period = periods.get(key)
        if period is None:
            continue
        for period_type in ("instant", "duration"):
            cid = _context_id(period, period_type)
            if cid in used_context_ids:
                emit_context(cid, period, period_type, ())

    for dctx in extra_contexts:
        if dctx.id not in used_context_ids:
            continue
        period = periods.get(dctx.period_key)
        if period is None:
            raise BuildError(f"컨텍스트 {dctx.id}: '{dctx.period_key}' 기간이 정의되지 않았습니다")
        emit_context(dctx.id, period, dctx.period_type, dctx.dims)

    UNIT_MEASURES = {
        "KRW": f"iso4217:{entity.currency}",
        "PURE": "xbrli:pure",
        "SHARES": "xbrli:shares",
    }
    used_units = {f.unit_id for f in facts if f.unit_id}
    for uid in sorted(used_units):
        measure_text = UNIT_MEASURES.get(uid)
        if measure_text is None:
            raise BuildError(f"알 수 없는 단위: {uid} (지원: {sorted(UNIT_MEASURES)})")
        unit = ET.SubElement(root, f"{{{NS['xbrli']}}}unit", id=uid)
        ET.SubElement(unit, f"{{{NS['xbrli']}}}measure").text = measure_text

    for fact in facts:
        prefix, local = fact.qname.split(":", 1)
        uri = NS.get(prefix)
        if uri is None:
            raise BuildError(f"알 수 없는 네임스페이스 접두어: {fact.qname}")
        el = ET.SubElement(root, f"{{{uri}}}{local}", contextRef=fact.context_id)
        if fact.unit_id:
            el.set("unitRef", fact.unit_id)
            if fact.decimals is not None:
                el.set("decimals", fact.decimals)
        el.text = str(fact.value)

    return ET.ElementTree(root)


def write_instance(tree: ET.ElementTree, out_path: str | Path) -> Path:
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    ET.indent(tree, space="  ")
    tree.write(out_path, encoding="utf-8", xml_declaration=True)
    return out_path
