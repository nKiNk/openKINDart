from __future__ import annotations

import csv
import json
import os
import urllib.parse
import urllib.request
from pathlib import Path

from core.xbrl.models import MappingRow, TBRow

API_URL = "https://opendart.fss.or.kr/api/xbrlTaxonomy.json"
API_KEY_ENV = "OPENDART_API_KEY"

ALL_SJ_DIVS = (
    [f"BS{i}" for i in range(1, 5)] + [f"IS{i}" for i in range(1, 5)]
    + [f"CIS{i}" for i in range(1, 5)] + [f"DCIS{i}" for i in range(1, 9)]
    + [f"CF{i}" for i in range(1, 5)] + [f"SCE{i}" for i in range(1, 3)]
)
FORM_FIELDS = ["sj_div", "account_id", "account_nm", "bsns_de",
               "label_kor", "label_eng", "data_tp", "ifrs_ref"]


class FormsError(RuntimeError):
    pass


def fetch_form(sj_div: str, api_key: str) -> list[dict]:
    params = urllib.parse.urlencode({"crtfc_key": api_key, "sj_div": sj_div})
    from core.dart.client import request_url
    data = request_url(f"{API_URL}?{params}", timeout=30)
    status = data.get("status")
    if status == "013":
        return []
    if status != "000":
        raise FormsError(f"{sj_div}: OpenDART 오류 {status} — {data.get('message')}")
    return data.get("list", [])


def download_forms(out_dir: str | Path, sj_divs: list[str] | None = None,
                   api_key: str | None = None) -> list[tuple[str, int]]:
    from core.dart.client import keys
    api_key = ",".join(keys(api_key))
    if not api_key:
        raise FormsError(
            f"OpenDART 인증키가 필요합니다. 환경변수 {API_KEY_ENV} 를 설정하세요 "
            "(발급: https://opendart.fss.or.kr → 인증키 신청)")
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    results = []
    for sj_div in (sj_divs or ALL_SJ_DIVS):
        rows = fetch_form(sj_div, api_key)
        if not rows:
            results.append((sj_div, 0))
            continue
        with (out_dir / f"{sj_div}.csv").open("w", encoding="utf-8-sig", newline="") as f:
            w = csv.DictWriter(f, fieldnames=FORM_FIELDS, extrasaction="ignore")
            w.writeheader()
            w.writerows(rows)
        results.append((sj_div, len(rows)))
    return results


def _element_amounts(tb: list[TBRow], mapping: dict[str, MappingRow]):
    out: dict[str, list] = {}
    for row in tb:
        m = mapping.get(row.account_code)
        if m is None or not m.element:
            continue
        eid = f"{m.prefix.replace(':', '_')}_{m.element}"
        cur, pri, names = out.setdefault(eid, [0, None, []])
        out[eid][0] = cur + m.sign * row.amount_current
        if row.amount_prior is not None:
            out[eid][1] = (pri or 0) + m.sign * row.amount_prior
        names.append(row.account_name)
    return out


def build_worksheet(
    tb: list[TBRow],
    mapping: dict[str, MappingRow],
    form_csv: str | Path | None = None,
) -> list[dict]:
    amounts = _element_amounts(tb, mapping)
    rows: list[dict] = []
    used: set[str] = set()

    if form_csv:
        with Path(form_csv).open(encoding="utf-8-sig", newline="") as f:
            for form_row in csv.DictReader(f):
                eid = form_row["account_id"].strip()
                amt = amounts.get(eid)
                used.add(eid)
                rows.append({
                    "account_id": eid,
                    "label_kor": form_row.get("label_kor", ""),
                    "amount_current": amt[0] if amt else "",
                    "amount_prior": (amt[1] if amt and amt[1] is not None else ""),
                    "source_accounts": " + ".join(amt[2]) if amt else "",
                    "flag": "" if amt else "서식계정-미사용",
                })
        for eid, (cur, pri, names) in amounts.items():
            if eid not in used:
                rows.append({
                    "account_id": eid, "label_kor": "",
                    "amount_current": cur,
                    "amount_prior": pri if pri is not None else "",
                    "source_accounts": " + ".join(names),
                    "flag": "서식외-검토필요",
                })
    else:
        for eid, (cur, pri, names) in amounts.items():
            rows.append({
                "account_id": eid, "label_kor": "",
                "amount_current": cur,
                "amount_prior": pri if pri is not None else "",
                "source_accounts": " + ".join(names), "flag": "",
            })
    return rows


def write_worksheet(rows: list[dict], out_path: str | Path) -> Path:
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with out_path.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["account_id", "label_kor", "amount_current",
                                          "amount_prior", "source_accounts", "flag"])
        w.writeheader()
        w.writerows(rows)
    return out_path
