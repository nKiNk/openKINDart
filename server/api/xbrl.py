from __future__ import annotations

import re
import math
import tempfile
from pathlib import Path

import yaml
from fastapi import APIRouter, File, HTTPException, UploadFile

from core.config import Settings

router = APIRouter(prefix="/api/xbrl", tags=["xbrl"])

VALID_STATEMENTS = ("BS", "IS", "CIS", "CF", "SCE")
VALID_FS_TYPES = ("separate", "consolidated")


def _bd_dir() -> Path:
    return Path(Settings.load().workspace or ".") / "backdata"


def _load(dataset: str) -> tuple[dict, str]:
    p = _bd_dir() / f"{dataset}.yaml"
    if not p.exists():
        return {}, f"없음 (backdata/{dataset}.yaml)"
    try:
        parsed = yaml.safe_load(p.read_text(encoding="utf-8"))
    except Exception as e:
        raise HTTPException(400, f"backdata/{dataset}.yaml 파싱 실패: {e}")
    if not isinstance(parsed, dict):
        raise HTTPException(400, f"backdata/{dataset}.yaml 최상위가 매핑이 아닙니다.")
    return parsed, f"backdata/{dataset}.yaml"


def _fv(rec: dict, field: str):
    got = (rec or {}).get(field)
    return got.get("value") if isinstance(got, dict) else got


def _fstatus(rec: dict, field: str):
    got = (rec or {}).get(field)
    return got.get("status") if isinstance(got, dict) else None


_PERIOD_RE = re.compile(r"^(\d{4})(FY|H[12]|Q[1-4])$")


def _period_sort_key(code: str) -> tuple:
    m = _PERIOD_RE.match(code or "")
    if not m:
        return (0, 0)
    month = {"FY": 12, "H1": 6, "H2": 12,
             "Q1": 3, "Q2": 6, "Q3": 9, "Q4": 12}.get(m.group(2), 0)
    return (int(m.group(1)), month)


@router.get("/grid")
def grid(statement: str = "BS", fs_type: str = "separate"):
    statement = (statement or "").strip().upper()
    fs_type = (fs_type or "separate").strip().lower()
    if statement not in VALID_STATEMENTS:
        raise HTTPException(400, f"statement 는 {'|'.join(VALID_STATEMENTS)} 중 하나입니다.")
    if fs_type not in VALID_FS_TYPES:
        raise HTTPException(400, f"fs_type 은 {'|'.join(VALID_FS_TYPES)} 중 하나입니다.")

    am, src_am = _load("account_mapping")
    fsa, src_fs = _load("fs_amounts")
    fsa_records = fsa.get("records") or {}

    rows: list[dict] = []
    by_id: dict[str, dict] = {}
    for code, rec in (am.get("records") or {}).items():
        if not isinstance(rec, dict) or _fv(rec, "excluded") is True:
            continue
        element = _fv(rec, "element")
        if not element:
            continue
        if (_fv(rec, "statement") or "").strip().upper() != statement:
            continue
        prefix = (_fv(rec, "prefix") or "").strip()
        account_id = f"{prefix.replace(':', '_')}_{element}"
        st = _fstatus(rec, "element") or "confirmed"
        row = by_id.get(account_id)
        if row is None:
            row = {
                "account_id": account_id,
                "element": element,
                "prefix": prefix,
                "label": _fv(rec, "account_name") or element,
                "period_type": _fv(rec, "period_type") or "",
                "parent_element": _fv(rec, "parent_element") or "",
                "status": st,
                "source_accounts": [],
                "account_codes": [],
            }
            by_id[account_id] = row
            rows.append(row)
        if st == "draft":
            row["status"] = "draft"
        name = _fv(rec, "account_name")
        if name:
            row["source_accounts"].append(name)
        row["account_codes"].append(str(code))

    index = {r["element"]: r for r in rows}
    for r in rows:
        depth, cur, hops = 0, r["parent_element"], 0
        while cur and cur in index and hops < 10:
            depth += 1
            hops += 1
            cur = index[cur]["parent_element"]
        r["depth"] = depth

    periods: set[str] = set()
    for r in rows:
        pfx = f"{r['account_id']}|{fs_type}|"
        vals: dict = {}
        for rk, frec in fsa_records.items():
            if not str(rk).startswith(pfx):
                continue
            period = str(rk).split("|")[-1]
            vals[period] = {"amount": _fv(frec, "amount"),
                            "status": _fstatus(frec, "amount"),
                            "record_key": str(rk)}
            lk = _fv(frec, "label_kor")
            if lk:
                r["label"] = lk
            periods.add(period)
        r["values"] = vals

    return {
        "ok": True,
        "statement": statement,
        "fs_type": fs_type,
        "source": f"mapping={src_am}, amounts={src_fs}",
        "columns": sorted(periods, key=_period_sort_key, reverse=True),
        "rows": rows,
        "row_count": len(rows),
    }


@router.get("/notes")
def notes():
    nt, source = _load("xbrl_notes")
    records = nt.get("records") or {}

    groups: dict[str, dict] = {}
    order: list[str] = []
    periods: set[str] = set()
    for rk, rec in records.items():
        if not isinstance(rec, dict):
            continue
        parts = str(rk).split("|")
        if len(parts) < 3:
            continue
        note_id, concept, period = parts[0], parts[1], parts[2]
        seq = parts[3] if len(parts) > 3 else "1"
        g = groups.get(note_id)
        if g is None:
            g = {"note_id": note_id, "rows": {}, "row_order": []}
            groups[note_id] = g
            order.append(note_id)
        dims = _fv(rec, "dims") or ""
        rkey = f"{concept}|{dims}|{seq}"
        row = g["rows"].get(rkey)
        if row is None:
            row = {
                "concept": concept,
                "element": f"{_fv(rec, 'prefix') or ''}:{_fv(rec, 'element') or concept}",
                "kind": _fv(rec, "kind") or "fact",
                "dims": dims,
                "note": _fv(rec, "note") or _fv(rec, "body_ref") or "",
                "period_type": _fv(rec, "period_type") or "",
                "values": {},
            }
            g["rows"][rkey] = row
            g["row_order"].append(rkey)
        val = _fv(rec, "fact_value")
        if val is None and _fv(rec, "kind") == "textblock":
            val = "(본문)"
        row["values"][period] = {"value": val,
                                 "status": _fstatus(rec, "fact_value"),
                                 "record_key": str(rk)}
        periods.add(period)

    out = [{"note_id": nid,
            "rows": [groups[nid]["rows"][k] for k in groups[nid]["row_order"]],
            "row_count": len(groups[nid]["row_order"])} for nid in order]
    return {
        "ok": True,
        "kind": "notes",
        "source": source,
        "columns": sorted(periods, key=_period_sort_key, reverse=True),
        "groups": out,
        "group_count": len(out),
        "row_count": sum(g["row_count"] for g in out),
    }


_SEVERITY_KO = {"error": "오류", "warning": "경고", "info": "안내"}
_CODE_KO = {
    "DANGLING_CONTEXT": "정의되지 않은 컨텍스트를 참조",
    "DANGLING_UNIT": "정의되지 않은 단위를 참조",
    "DUP_INCONSISTENT": "같은 항목이 서로 다른 값으로 중복",
    "DUP_CONSISTENT": "같은 항목이 같은 값으로 중복",
    "UNDECLARED": "택소노미에 선언되지 않은 원소",
    "IDENTITY": "재무제표 항등식 불일치",
}


@router.post("/inspect")
async def inspect(file: UploadFile = File(...)):
    from core.xbrl import inspector

    data = await file.read()
    if not data:
        raise HTTPException(400, "빈 파일입니다.")
    name = file.filename or "instance.xbrl"

    declared = None
    tx = (Settings.load().xbrl_taxonomy_dir or "").strip()
    if tx and Path(tx).is_dir():
        try:
            from core.xbrl.taxonomy import declared_names
            declared = declared_names(tx)
        except Exception:
            declared = None

    with tempfile.TemporaryDirectory() as td:
        p = Path(td) / Path(name).name
        p.write_bytes(data)
        try:
            inv, issues = inspector.check_instance(p, declared=declared)
        except Exception as e:
            raise HTTPException(400, f"인스턴스 파싱 실패: {type(e).__name__}: {e}")

    items = []
    for i in issues:
        items.append({
            "code": i.code,
            "severity": i.level,
            "severity_ko": _SEVERITY_KO.get(i.level, i.level),
            "title": _CODE_KO.get(i.code, i.code),
            "message": i.message,
        })
    n_err = sum(1 for i in items if i["severity"] == "error")
    return {
        "ok": True,
        "filename": name,
        "fact_count": len(getattr(inv, "facts", []) or []),
        "context_count": len(getattr(inv, "contexts", {}) or {}),
        "unit_count": len(getattr(inv, "units", {}) or {}),
        "taxonomy": ("설정됨" if declared else "미설정 — 미선언 원소 검사 생략"),
        "issues": items,
        "error_count": n_err,
        "warning_count": len(items) - n_err,
        "verdict": ("오류 없음" if n_err == 0 else f"오류 {n_err}건"),
    }


DATASETS = {"account_mapping": "계정 매핑", "fs_amounts": "재무제표 금액", "xbrl_notes": "주석"}


def _dataset_name(dataset: str) -> str:
    if dataset not in DATASETS:
        raise HTTPException(400, "지원하지 않는 자료 종류입니다.")
    return dataset


@router.get('/datasets/{dataset}/example')
def dataset_example(dataset: str):
    from fastapi.responses import FileResponse
    name = _dataset_name(dataset)
    path = Path(__file__).resolve().parents[2] / 'workspace-template' / 'backdata' / f'{name}.example.yaml'
    return FileResponse(path, filename=path.name, media_type='application/yaml')


def _validate_dataset(name: str, data: bytes) -> dict:
    try:
        parsed = yaml.safe_load(data.decode('utf-8-sig'))
    except (UnicodeError, yaml.YAMLError) as exc:
        raise HTTPException(400, 'UTF-8 YAML 파일을 확인하세요.') from exc
    if not isinstance(parsed, dict) or parsed.get('dataset_id') != name:
        raise HTTPException(400, '선택한 자료 종류와 파일의 dataset_id가 다릅니다.')
    records = parsed.get('records')
    if not isinstance(records, dict) or not records:
        raise HTTPException(400, 'records에 자료를 한 건 이상 입력하세요.')
    for key, rec in records.items():
        if not isinstance(rec, dict):
            raise HTTPException(400, f'{key}: 항목 형식을 확인하세요.')
        for field in ('element', 'prefix', 'statement', 'period_type', 'parent_element',
                      'account_name', 'label_kor', 'kind', 'dims', 'note', 'body_ref'):
            value = _fv(rec, field)
            if value is not None and not isinstance(value, str):
                raise HTTPException(400, f'{key}: {field}에 문자를 입력하세요.')
        if name == 'account_mapping':
            if not _fv(rec, 'element') or _fv(rec, 'statement') not in VALID_STATEMENTS:
                raise HTTPException(400, f'{key}: 원소명·재무제표 종류를 확인하세요.')
        else:
            parts = str(key).split('|')
            period = parts[2] if len(parts) >= 3 else ''
            if not _PERIOD_RE.fullmatch(period):
                raise HTTPException(400, f'{key}: 기간 형식을 확인하세요. 예: 2026Q1')
            field = 'amount' if name == 'fs_amounts' else ('fact_value' if _fv(rec, 'kind') != 'textblock' else 'body')
            value = _fv(rec, field)
            if field != 'body' and (not isinstance(value, (int, float)) or isinstance(value, bool) or (isinstance(value, float) and not math.isfinite(value))):
                raise HTTPException(400, f'{key}: {field}에 숫자를 입력하세요.')
            if name == 'fs_amounts' and parts[1] not in VALID_FS_TYPES:
                raise HTTPException(400, f'{key}: 연결·별도 구분을 확인하세요.')
    return parsed


@router.post('/datasets/{dataset}')
async def import_dataset(dataset: str, file: UploadFile = File(...)):
    from core.fsatomic import write_bytes
    from uuid import uuid4
    name = _dataset_name(dataset)
    data = await file.read(5 * 1024 * 1024 + 1)
    if len(data) > 5 * 1024 * 1024:
        raise HTTPException(400, '파일은 5MB 이하로 올리세요.')
    parsed = _validate_dataset(name, data)
    path = _bd_dir() / f'{name}.yaml'
    backup = None
    if path.exists():
        backup = path.parent / '.history' / f'{name}.{uuid4().hex}.yaml'
        write_bytes(backup, path.read_bytes())
    write_bytes(path, data)
    return {'ok': True, 'count': len(parsed['records']), 'backup': str(backup) if backup else None}
