from __future__ import annotations

import calendar
import re
from datetime import date, timedelta

TOKEN_HELP = ("today · yesterday · -1d/-7d(일) · -1w(주) · -1m/-3m(개월) · -1y(년) · "
              "month_start · month_end · year_start · year_end · quarter_start")

_REL = re.compile(r"^-(\d{1,3})([dwmy])$", re.I)
_WORDS = {"today", "yesterday", "month_start", "month_end",
          "year_start", "year_end", "quarter_start"}


def is_relative(value: str) -> bool:
    v = str(value or "").strip().lower()
    return v in _WORDS or bool(_REL.match(v))


def _minus_months(d: date, n: int) -> date:
    y, m = divmod((d.year * 12 + d.month - 1) - n, 12)
    m += 1
    return d.replace(year=y, month=m, day=min(d.day, calendar.monthrange(y, m)[1]))


def resolve(value: str, today: date | None = None) -> str:
    v = str(value or "").strip()
    low = v.lower()
    d = today or date.today()
    if low == "today":
        return d.strftime("%Y%m%d")
    if low == "yesterday":
        return (d - timedelta(days=1)).strftime("%Y%m%d")
    if low == "month_start":
        return d.replace(day=1).strftime("%Y%m%d")
    if low == "month_end":
        return d.replace(day=calendar.monthrange(d.year, d.month)[1]).strftime("%Y%m%d")
    if low == "year_start":
        return d.replace(month=1, day=1).strftime("%Y%m%d")
    if low == "year_end":
        return d.replace(month=12, day=31).strftime("%Y%m%d")
    if low == "quarter_start":
        return d.replace(month=((d.month - 1) // 3) * 3 + 1, day=1).strftime("%Y%m%d")
    m = _REL.match(low)
    if m:
        n, unit = int(m.group(1)), m.group(2)
        if unit == "d":
            return (d - timedelta(days=n)).strftime("%Y%m%d")
        if unit == "w":
            return (d - timedelta(weeks=n)).strftime("%Y%m%d")
        if unit == "m":
            return _minus_months(d, n).strftime("%Y%m%d")
        if unit == "y":
            return _minus_months(d, n * 12).strftime("%Y%m%d")
    return v


def resolve_params(params: dict, today: date | None = None) -> dict:
    return {k: resolve(v, today) for k, v in (params or {}).items()}
