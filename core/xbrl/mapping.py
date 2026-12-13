from __future__ import annotations

import csv
from pathlib import Path

from core.xbrl.models import MappingRow

REQUIRED_COLUMNS = {
    "account_code", "account_name", "prefix", "element",
    "statement", "period_type", "sign", "parent_element",
}
VALID_PERIOD_TYPES = {"instant", "duration"}
VALID_STATEMENTS = {"BS", "IS", "CF", "SCE"}


class MappingError(ValueError):
    pass


def load_mapping(path: str | Path) -> dict[str, MappingRow]:
    path = Path(path)
    rows: dict[str, MappingRow] = {}
    with path.open(encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        missing = REQUIRED_COLUMNS - set(reader.fieldnames or [])
        if missing:
            raise MappingError(f"매핑표에 필수 컬럼이 없습니다: {sorted(missing)}")
        for lineno, raw in enumerate(reader, start=2):
            code = raw["account_code"].strip()
            if not code:
                continue
            if code in rows:
                raise MappingError(f"{path.name}:{lineno} 계정코드 중복: {code}")
            if not raw["element"].strip():
                rows[code] = MappingRow(code, raw["account_name"].strip(),
                                        "", "", "", "", 1, "")
                continue
            period_type = raw["period_type"].strip()
            if period_type not in VALID_PERIOD_TYPES:
                raise MappingError(
                    f"{path.name}:{lineno} period_type 오류 '{period_type}' (instant|duration)")
            statement = raw["statement"].strip()
            if statement not in VALID_STATEMENTS:
                raise MappingError(
                    f"{path.name}:{lineno} statement 오류 '{statement}' ({'|'.join(sorted(VALID_STATEMENTS))})")
            try:
                sign = int(raw["sign"])
            except ValueError as e:
                raise MappingError(f"{path.name}:{lineno} sign 은 1 또는 -1 이어야 합니다") from e
            if sign not in (1, -1):
                raise MappingError(f"{path.name}:{lineno} sign 은 1 또는 -1 이어야 합니다")
            rows[code] = MappingRow(
                account_code=code,
                account_name=raw["account_name"].strip(),
                prefix=raw["prefix"].strip(),
                element=raw["element"].strip(),
                statement=statement,
                period_type=period_type,
                sign=sign,
                parent_element=raw["parent_element"].strip(),
            )
    if not rows:
        raise MappingError(f"{path.name}: 매핑 행이 없습니다")
    return rows
