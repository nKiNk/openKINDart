from __future__ import annotations

import json
import re
import time
from pathlib import Path

from core.backdata import impact

_DS_RE = re.compile(r"^[A-Za-z0-9_]+$")


def _entry(field: str, value, source_doc: str, source_loc: str) -> str:
    src = f"{{type: 사용자제공"
    if source_doc:
        src += f", doc: {json.dumps(str(source_doc), ensure_ascii=False)}"
    if source_loc:
        src += f", loc: {json.dumps(str(source_loc), ensure_ascii=False)}"
    src += "}"
    return (f"{field}: {{value: {json.dumps(str(value), ensure_ascii=False)}, "
            f"source: {src}, status: confirmed}}")


def register(bd_dir: Path, mapping_path: Path, *, dataset: str, record_key: str,
             field: str, value, source_doc: str = "", source_loc: str = "",
             manifest_id: str = "", cell: str = "") -> dict:
    dataset, record_key, field = str(dataset).strip(), str(record_key).strip(), str(field).strip()
    if not (dataset and record_key and field):
        raise ValueError("dataset·record_key·field 를 모두 넣으세요")
    if not _DS_RE.fullmatch(dataset):
        raise ValueError("dataset 은 영문/숫자/밑줄만 됩니다")
    bd_dir = Path(bd_dir)
    bd_dir.mkdir(parents=True, exist_ok=True)
    yml = bd_dir / f"{dataset}.yaml"
    entry = _entry(field, value, source_doc, source_loc)
    how = ""
    if yml.exists():
        text = yml.read_text(encoding="utf-8")
        patched, _why = impact.patch_backdata_value(text, record_key, field, str(value))
        if patched is not None:
            yml.write_text(patched, encoding="utf-8")
            how = "patched"
        else:
            data = impact._yaml_load(text) or {}
            recs = data.get("records") or {}
            if record_key in recs:
                pat = re.compile(r'^(  ["\']?' + re.escape(record_key) + r'["\']?:\s*)$', re.M)
                m = pat.search(text)
                if not m:
                    raise ValueError(f"레코드 '{record_key}' 위치를 못 찾음")
                text = text[:m.end()] + "\n    " + entry + text[m.end():]
                how = "field_added"
            else:
                text = text.rstrip("\n") + f'\n\n  "{record_key}":\n    ' + entry + "\n"
                how = "record_added"
            yml.write_text(text, encoding="utf-8")
    else:
        yml.write_text(f"# KINDart 승격으로 생성 ({time.strftime('%Y-%m-%d')})\n"
                       f"dataset_id: {dataset}\nrecords:\n  \"{record_key}\":\n    "
                       + entry + "\n", encoding="utf-8")
        how = "created"

    mapping_path = Path(mapping_path)
    try:
        mp = json.loads(mapping_path.read_text(encoding="utf-8")) if mapping_path.exists() else {}
    except Exception:
        mp = {}
    key = manifest_id or f"{dataset}.{record_key}.{field}"
    rule = dict(mp.get(key) or {})
    rule["binding"] = {"dataset": dataset, "record_key": record_key, "field": field}
    if cell:
        rule["cell"] = cell
    if source_doc or source_loc:
        rule["src"] = " · ".join(x for x in (source_doc, source_loc) if x)
    mp[key] = rule
    mapping_path.parent.mkdir(parents=True, exist_ok=True)
    mapping_path.write_text(json.dumps(mp, ensure_ascii=False, indent=1), encoding="utf-8")
    return {"yaml": how, "mapping_key": key}


def unregister(bd_dir: Path, mapping_path: Path, cells: set[str]) -> dict:
    mapping_path = Path(mapping_path)
    try:
        mp = json.loads(mapping_path.read_text(encoding="utf-8")) if mapping_path.exists() else {}
    except Exception:
        mp = {}
    hit_keys = []
    for k, rule in (mp or {}).items():
        b = (rule or {}).get("binding") or {}
        cell = (str((rule or {}).get("cell") or "")
                or str((b.get("target_locator") or {}).get("cell_id") or ""))
        if cell and cell in cells:
            hit_keys.append(k)
    removed = yaml_removed = 0
    warns: list[str] = []
    for k in hit_keys:
        b = (mp[k] or {}).get("binding") or {}
        ds, rk, fd = (str(b.get("dataset") or ""), str(b.get("record_key") or ""),
                      str(b.get("field") or ""))
        yml = Path(bd_dir) / f"{ds}.yaml"
        if ds and rk and fd and yml.exists():
            text = yml.read_text(encoding="utf-8")
            rec_pat = re.compile(
                r'(^  ["\']?' + re.escape(rk) + r'["\']?:\s*\n)((?:    .*\n?)*)', re.M)
            m = rec_pat.search(text)
            if m:
                body = m.group(2)
                fld_pat = re.compile(r'^    ' + re.escape(fd) + r':\s*\{.*\}\s*\n?', re.M)
                nbody, n = fld_pat.subn("", body)
                if n:
                    if nbody.strip():
                        text = text[:m.start(2)] + nbody + text[m.end(2):]
                    else:
                        text = text[:m.start(1)] + text[m.end(2):]
                    yml.write_text(text, encoding="utf-8")
                    yaml_removed += n
                else:
                    warns.append(f"{ds}.{rk}.{fd}: 정본 형식이 달라 연결만 해제")
        del mp[k]
        removed += 1
    if hit_keys:
        mapping_path.write_text(json.dumps(mp, ensure_ascii=False, indent=1),
                                encoding="utf-8")
    return {"removed": removed, "yaml_removed": yaml_removed, "warns": warns}
