from __future__ import annotations

import csv
from pathlib import Path

from core.xbrl.models import TBRow


class InputError(ValueError):
    pass


def _parse_amount(raw: str, where: str) -> int | None:
    s = raw.strip().replace(",", "")
    if s == "":
        return None
    try:
        return int(s)
    except ValueError as e:
        raise InputError(f"{where} 금액 파싱 실패: '{raw}'") from e


def load_trial_balance(path: str | Path) -> list[TBRow]:
    path = Path(path)
    rows: list[TBRow] = []
    with path.open(encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        fields = set(reader.fieldnames or [])
        if not {"account_code", "amount_current"} <= fields:
            raise InputError("시산표에는 최소 account_code, amount_current 컬럼이 필요합니다")
        for lineno, raw in enumerate(reader, start=2):
            code = raw["account_code"].strip()
            if not code:
                continue
            where = f"{path.name}:{lineno}"
            current = _parse_amount(raw["amount_current"], where)
            if current is None:
                raise InputError(f"{where} 당기 금액이 비어 있습니다")
            prior = _parse_amount(raw.get("amount_prior", ""), where)
            rows.append(TBRow(
                account_code=code,
                account_name=raw.get("account_name", "").strip(),
                amount_current=current,
                amount_prior=prior,
            ))
    if not rows:
        raise InputError(f"{path.name}: 데이터 행이 없습니다")
    return rows
