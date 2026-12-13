from __future__ import annotations

import csv
from pathlib import Path

from core.xbrl.models import DimContext, Fact, Period

VALID_UNITS = {"KRW", "PURE", "SHARES"}
KNOWN_PREFIXES = {"ifrs-full", "dart", "dart-gcd"}


class NotesError(ValueError):
    pass


def _parse_dims(raw: str, where: str) -> tuple[tuple[str, str], ...]:
    raw = raw.strip()
    if not raw:
        return ()
    dims = []
    for part in raw.split(";"):
        part = part.strip()
        if not part:
            continue
        axis, _, member = part.partition("=")
        axis, member = axis.strip(), member.strip()
        if not axis or not member:
            raise NotesError(f"{where}: dims 형식 오류 '{part}' (축qname=멤버qname)")
        for q in (axis, member):
            prefix = q.split(":", 1)[0]
            if prefix not in KNOWN_PREFIXES:
                raise NotesError(
                    f"{where}: 지원하지 않는 접두어 '{q}' — 회사 확장 멤버는 DART 작성기에서 처리")
        dims.append((axis, member))
    return tuple(dims)


def _context_id_for(period: Period, period_type: str,
                    dims: tuple[tuple[str, str], ...]) -> str:
    base = f"{period.label}_{'I' if period_type == 'instant' else 'D'}"
    suffix = "_".join(f"{a.split(':')[1]}_{m.split(':')[1]}" for a, m in dims)
    return f"{base}_{suffix}" if suffix else base


def load_notes_dir(
    notes_dir: str | Path,
    periods: dict[str, Period | None],
) -> tuple[list[Fact], list[DimContext], list[str]]:
    notes_dir = Path(notes_dir)
    facts: list[Fact] = []
    contexts: dict[str, DimContext] = {}
    warnings: list[str] = []

    def register_context(period_key: str, period_type: str,
                         dims: tuple[tuple[str, str], ...], where: str) -> str:
        period = periods.get(period_key)
        if period is None:
            raise NotesError(f"{where}: '{period_key}' 기간이 정의되지 않았습니다 "
                             "(전기 주석이면 --prior-* 옵션 필요)")
        cid = _context_id_for(period, period_type, dims)
        if dims and cid not in contexts:
            contexts[cid] = DimContext(cid, period_key, period_type, dims)
        return cid

    for path in sorted(notes_dir.glob("facts_*.csv")):
        with path.open(encoding="utf-8-sig", newline="") as f:
            for lineno, raw in enumerate(csv.DictReader(f), start=2):
                where = f"{path.name}:{lineno}"
                element = (raw.get("element") or "").strip()
                if not element:
                    continue
                prefix = (raw.get("prefix") or "ifrs-full").strip()
                period_key = (raw.get("period") or "current").strip()
                period_type = (raw.get("period_type") or "").strip()
                if period_type not in ("instant", "duration"):
                    raise NotesError(f"{where}: period_type 오류 '{period_type}'")
                unit = (raw.get("unit") or "KRW").strip().upper()
                if unit not in VALID_UNITS:
                    raise NotesError(f"{where}: unit 오류 '{unit}' ({'|'.join(sorted(VALID_UNITS))})")
                try:
                    value = int((raw.get("value") or "").replace(",", "").strip())
                except ValueError as e:
                    raise NotesError(f"{where}: value 파싱 실패 '{raw.get('value')}'") from e
                dims = _parse_dims(raw.get("dims") or "", where)
                cid = register_context(period_key, period_type, dims, where)
                facts.append(Fact(
                    qname=f"{prefix}:{element}", context_id=cid, unit_id=unit,
                    value=value, decimals=(raw.get("decimals") or "0").strip(),
                ))

    tb_csv = notes_dir / "textblocks.csv"
    if tb_csv.exists():
        with tb_csv.open(encoding="utf-8-sig", newline="") as f:
            for lineno, raw in enumerate(csv.DictReader(f), start=2):
                where = f"{tb_csv.name}:{lineno}"
                element = (raw.get("element") or "").strip()
                if not element:
                    continue
                prefix = (raw.get("prefix") or "ifrs-full").strip()
                period_key = (raw.get("period") or "current").strip()
                file_rel = (raw.get("file") or "").strip()
                body_path = notes_dir / file_rel
                if not body_path.is_file():
                    raise NotesError(f"{where}: 본문 파일 없음 '{body_path}'")
                body = body_path.read_text(encoding="utf-8").strip()
                if not body:
                    warnings.append(f"{where}: 본문 파일이 비어 있음 '{file_rel}'")
                cid = register_context(period_key, "duration", (), where)
                facts.append(Fact(qname=f"{prefix}:{element}", context_id=cid,
                                  unit_id=None, value=body, decimals=None))

    if not facts:
        warnings.append(f"{notes_dir}: 주석 입력이 없습니다 (facts_*.csv / textblocks.csv)")
    return facts, list(contexts.values()), warnings
