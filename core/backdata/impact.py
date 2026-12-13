from __future__ import annotations

import json
import re

try:
    import yaml
    _HAS_YAML = True
except Exception:  # pragma: no cover
    _HAS_YAML = False

try:
    from core.revision import dsd_locator
except ImportError:
    import dsd_locator


class ImpactParseError(Exception):

    def __init__(self, rel: str, cause: object):
        super().__init__(f"{rel}: {cause}")
        self.rel = rel


def _yaml_load(text: str):
    if not _HAS_YAML:
        return None
    try:
        data = yaml.safe_load(text)
    except Exception:
        return None
    return data if isinstance(data, dict) else None


_ITEM_SPLIT = re.compile(r"\n\s*-\s+id:\s*")
_INLINE_BD = re.compile(r"^\s*backdata:\s*\{(.*?)\}\s*$", re.M | re.S)
_KV = re.compile(r"(\w+)\s*:\s*(?:\"([^\"]*)\"|'([^']*)'|([^,}\n]+))")


def _backdata_fallback(text: str):
    items = []
    for block in _ITEM_SPLIT.split(text)[1:]:
        item_id = block.splitlines()[0].split("#")[0].strip().strip("\"'")
        bd = None
        m = _INLINE_BD.search(block)
        if m:
            bd = {}
            for k, dq, sq, plain in _KV.findall(m.group(1)):
                bd[k] = (dq or sq or (plain or "").strip())
        else:
            m2 = re.search(r"^(\s*)backdata:\s*$((?:\n\1\s+.+$)+)", block, re.M)
            if m2:
                bd = {}
                for line in m2.group(2).splitlines():
                    mm = re.match(r"\s*(\w+)\s*:\s*(.+?)\s*$", line)
                    if mm:
                        bd[mm.group(1)] = mm.group(2).split("#")[0].strip().strip("\"'")
        if bd:
            items.append({"id": item_id, "backdata": bd})
    return {"items": items} if items else None


def _format_scalar(v: str) -> str:
    s = str(v).strip()
    n = s.replace(",", "")
    if re.fullmatch(r"-?\d+", n):
        return n
    return json.dumps(s, ensure_ascii=False)


def _split_scalar_comment(tail: str):
    t = tail.strip()
    if t.startswith(("|", ">")):
        return None
    if t.startswith('"'):
        i = 1
        while i < len(t):
            if t[i] == "\\":
                i += 2
                continue
            if t[i] == '"':
                break
            i += 1
        if i >= len(t):
            return None
        rest = t[i + 1:].strip()
        if rest and not rest.startswith("#"):
            return None
        return t[: i + 1], rest
    if t.startswith("'"):
        i = 1
        while i < len(t):
            if t[i] == "'":
                if i + 1 < len(t) and t[i + 1] == "'":
                    i += 2
                    continue
                break
            i += 1
        if i >= len(t):
            return None
        rest = t[i + 1:].strip()
        if rest and not rest.startswith("#"):
            return None
        return t[: i + 1], rest
    m = re.search(r"\s#", t)
    if m:
        return t[: m.start()].rstrip(), t[m.start():].strip()
    return t, ""


def _expected_value(new_value: str):
    s = str(new_value).strip()
    n = s.replace(",", "")
    if re.fullmatch(r"-?\d+", n):
        return int(n)
    return s


_PLAIN_TOKEN = re.compile(r"^[0-9A-Za-z_][0-9A-Za-z_.-]*$")


def _locate_record_field(lines: list, record_key: str, field: str):
    rec_i = next((i for i, l in enumerate(lines)
                  if re.match(r"^records:\s*(#.*)?$", l)), None)
    if rec_i is None:
        return None, "records: 블록 없음"
    esc = re.escape(record_key)
    key_re = re.compile(r'^(\s+)(?:"%s"|\'%s\'|%s):\s*(#.*)?$' % (esc, esc, esc))
    key_i = key_indent = None
    for i in range(rec_i + 1, len(lines)):
        l = lines[i]
        if l.strip() and not l.startswith((" ", "\t")):
            break
        m = key_re.match(l)
        if m:
            key_i, key_indent = i, len(m.group(1))
            break
    if key_i is None:
        return None, f"record_key {record_key!r} 없음"
    fld_block_re = re.compile(r"^(\s+)%s:\s*(#.*)?$" % re.escape(field))
    fld_flow_re = re.compile(r"^(\s+)%s:\s*\{" % re.escape(field))
    for i in range(key_i + 1, len(lines)):
        l = lines[i]
        stripped = l.strip()
        if stripped and (len(l) - len(l.lstrip())) <= key_indent:
            break
        m = fld_block_re.match(l)
        if m and len(m.group(1)) > key_indent:
            return (i, len(m.group(1)), False), None
        m = fld_flow_re.match(l)
        if m and len(m.group(1)) > key_indent:
            return (i, len(m.group(1)), True), None
    return None, f"field {field!r} 없음"


def _flow_entries(body: str):
    entries = []
    depth = 0
    quote = None
    seg_start = 0
    cuts = []
    i = 0
    while i < len(body):
        c = body[i]
        if quote:
            if quote == '"' and c == "\\":
                i += 2
                continue
            if c == quote:
                quote = None
        elif c in "\"'":
            quote = c
        elif c in "{[":
            depth += 1
        elif c in "}]":
            depth -= 1
        elif c == "," and depth == 0:
            cuts.append((seg_start, i))
            seg_start = i + 1
        i += 1
    cuts.append((seg_start, len(body)))
    for s, e in cuts:
        seg = body[s:e]
        depth = 0
        quote = None
        colon = -1
        j = 0
        while j < len(seg):
            c = seg[j]
            if quote:
                if quote == '"' and c == "\\":
                    j += 2
                    continue
                if c == quote:
                    quote = None
            elif c in "\"'":
                quote = c
            elif c in "{[":
                depth += 1
            elif c in "}]":
                depth -= 1
            elif c == ":" and depth == 0:
                colon = j
                break
            j += 1
        if colon < 0:
            continue
        key = seg[:colon].strip().strip("\"'")
        val = seg[colon + 1:]
        pad = len(val) - len(val.lstrip())
        vs = s + colon + 1 + pad
        ve = s + colon + 1 + len(val.rstrip())
        entries.append((key, vs, ve))
    return entries


def _patch_flow_line(line: str, entry_key: str, new_scalar: str):
    try:
        open_i = line.index("{")
    except ValueError:
        return None, "flow 매핑 아님"
    depth = 0
    quote = None
    close_i = -1
    i = open_i
    while i < len(line):
        c = line[i]
        if quote:
            if quote == '"' and c == "\\":
                i += 2
                continue
            if c == quote:
                quote = None
        elif c in "\"'":
            quote = c
        elif c in "{[":
            depth += 1
        elif c in "}]":
            depth -= 1
            if depth == 0:
                close_i = i
                break
        i += 1
    if close_i < 0:
        return None, "flow 매핑이 한 줄에서 닫히지 않음(미지원)"
    tail = line[close_i + 1:].strip()
    if tail and not tail.startswith("#"):
        return None, "flow 매핑 뒤 잔여 내용(미지원)"
    body = line[open_i + 1:close_i]
    for key, vs, ve in _flow_entries(body):
        if key != entry_key:
            continue
        old = body[vs:ve]
        if old[:1] in ("{", "["):
            return None, f"{entry_key} 값이 중첩 구조 — 텍스트 패치 미지원"
        abs_s, abs_e = open_i + 1 + vs, open_i + 1 + ve
        return line[:abs_s] + new_scalar + line[abs_e:], old
    return None, f"flow 매핑에 {entry_key}: 항목 없음"


def patch_backdata_entry(text: str, record_key: str, field: str,
                         entry_key: str, new_value: str, plain: bool = False):
    lines = text.splitlines(keepends=True)
    loc, reason = _locate_record_field(lines, record_key, field)
    if loc is None:
        return None, reason
    fld_i, fld_indent, is_flow = loc
    s = str(new_value).strip()
    if plain and _PLAIN_TOKEN.match(s) and not re.fullmatch(r"-?\d+", s):
        scalar = s
    else:
        scalar = _format_scalar(new_value)

    if is_flow:
        new_line, why = _patch_flow_line(lines[fld_i], entry_key, scalar)
        if new_line is None:
            return None, why
        new_text = "".join(lines[:fld_i]) + new_line + "".join(lines[fld_i + 1:])
    else:
        val_re = re.compile(r"^(\s+)%s:(\s*)(.*)$" % re.escape(entry_key))
        new_text = None
        for i in range(fld_i + 1, len(lines)):
            l = lines[i]
            stripped = l.strip()
            if stripped and (len(l) - len(l.lstrip())) <= fld_indent:
                return None, f"{entry_key}: 줄 없음"
            m = val_re.match(l)
            if not m or len(m.group(1)) <= fld_indent:
                continue
            split = _split_scalar_comment(m.group(3))
            if split is None:
                return None, f"{entry_key} 형식(블록/멀티라인 스칼라) 미지원"
            _old, comment = split
            eol = "\n" if l.endswith("\n") else ""
            new_line = "%s%s: %s%s%s" % (
                m.group(1), entry_key, scalar,
                ("   " + comment) if comment else "", eol)
            new_text = "".join(lines[:i]) + new_line + "".join(lines[i + 1:])
            break
        if new_text is None:
            return None, f"{entry_key}: 줄 없음"

    if _HAS_YAML:
        data = _yaml_load(new_text)
        try:
            got = data["records"][record_key][field][entry_key]
        except Exception:
            return None, "패치 결과 재파싱 실패"
        expected = s if (plain and scalar == s) else _expected_value(new_value)
        if got != expected:
            return None, "패치 결과 값 불일치(보수적 중단)"
    return new_text, None


def patch_backdata_value(text: str, record_key: str, field: str,
                         new_value: str):
    return patch_backdata_entry(text, record_key, field, "value", new_value)


def patch_manifest_value(text: str, manifest_id: str, new_value: str):
    lines = text.splitlines(keepends=True)
    id_re = re.compile(r"^(\s*)-\s+id:\s*(.+?)\s*$")
    item_i = key_indent = None
    for i, l in enumerate(lines):
        m = id_re.match(l)
        if m and m.group(2).split("#")[0].strip().strip("\"'") == manifest_id:
            item_i = i
            key_indent = len(m.group(1)) + 2
            break
    if item_i is None:
        return None, f"항목 {manifest_id!r} 없음"
    val_re = re.compile(r"^(\s+)value:(\s*)(.*)$")
    for i in range(item_i + 1, len(lines)):
        l = lines[i]
        stripped = l.strip()
        indent = len(l) - len(l.lstrip())
        if stripped and (indent < key_indent or id_re.match(l)):
            return None, "항목에 value: 줄 없음"
        m = val_re.match(l)
        if not m or len(m.group(1)) != key_indent:
            continue
        split = _split_scalar_comment(m.group(3))
        if split is None:
            return None, "value 형식(블록/멀티라인 스칼라) 미지원"
        _old, comment = split
        eol = "\n" if l.endswith("\n") else ""
        new_line = "%svalue: %s%s%s" % (
            m.group(1), _format_scalar(new_value),
            ("   " + comment) if comment else "", eol)
        return "".join(lines[:i]) + new_line + "".join(lines[i + 1:]), None
    return None, "항목에 value: 줄 없음"


def manifest_item_value(text: str, manifest_id: str):
    data = _yaml_load(text)
    if not isinstance(data, dict):
        return False, "manifest 파싱 실패"
    for item in data.get("items") or []:
        if isinstance(item, dict) and str(item.get("id")) == str(manifest_id):
            return True, item.get("value")
    return False, f"항목 {manifest_id!r} 없음"


def patch_manifest_value_guarded(text: str, manifest_id: str,
                                 old_cell_value: str, new_value: str):
    found, cur = manifest_item_value(text, manifest_id)
    if not found:
        return None, f"skip: {cur}"
    if norm_value(cur) != norm_value(old_cell_value):
        return None, "skipped_narrative"
    new_text, reason = patch_manifest_value(text, manifest_id, new_value)
    if new_text is None:
        return None, f"skip: {reason}"
    return new_text, "updated"


def norm_value(v) -> str:
    return re.sub(r"[\s, ]", "", "" if v is None else str(v))


_UNIT_MULT = {"원": 1, "천원": 1_000, "백만원": 1_000_000, "억원": 100_000_000}


def _num(v):
    s = norm_value(v)
    if not s:
        return None
    neg = False
    if s.startswith("(") and s.endswith(")"):
        neg, s = True, s[1:-1]
    elif s[0] in "△▲-":
        neg, s = True, s[1:]
    try:
        n = float(s)
    except ValueError:
        return None
    return -n if neg else n


def unit_compare(doc_value, backdata_value, unit=None):
    d, b = _num(doc_value), _num(backdata_value)
    if d is None or b is None:
        return False, None
    if unit is not None:
        m = _UNIT_MULT.get(unit) if isinstance(unit, str) else None
        if m is None:
            try:
                m = float(unit)
            except (TypeError, ValueError):
                return False, None
        if not m:
            return False, None
        return abs(d * m - b) <= m, m
    for m in (1, 1_000, 1_000_000, 100_000_000):
        if abs(d * m - b) <= m / 2:
            return True, m
    return False, None


def _dataset_record(loader, dataset: str, record_key: str, field: str, cache: dict):
    if dataset not in cache:
        text = loader(dataset) if loader else None
        cache[dataset] = _yaml_load(text) if text else None
    data = cache[dataset]
    if not isinstance(data, dict):
        return None
    rec = ((data.get("records") or {}).get(record_key) or {}).get(field)
    return rec if isinstance(rec, dict) else None


def reconcile(text: str, mapping: dict, loader=None) -> list[dict]:
    out: list[dict] = []
    cache: dict = {}
    for mid, rule in (mapping or {}).items():
        if not isinstance(rule, dict):
            continue
        b = rule.get("binding")
        if not isinstance(b, dict):
            continue
        dataset = b.get("dataset") or b.get("dataset_id")
        rk = b.get("record_key")
        fd = b.get("field")
        tl = b.get("target_locator")
        entry: dict = {"manifest_id": mid, "dataset": dataset,
                       "record_key": rk, "field": fd}
        if not (dataset and rk and fd and isinstance(tl, dict)):
            entry.update(status="locator_fail", reason="binding 정보 불완전")
            out.append(entry)
            continue
        try:
            if "cell_id" in tl and not any(k in tl for k in ("path", "anchor")):
                loc = dsd_locator.locator_for_cell(text, cell_id=tl["cell_id"])
            else:
                loc = dict(tl)
            r = dsd_locator.resolve(text, loc)
            doc_val = r.get("current_value") or ""
            entry["cell_id"] = r.get("cell_id")
        except Exception as e:
            entry.update(status="locator_fail", reason=str(e))
            out.append(entry)
            continue
        entry["doc_value"] = doc_val
        rec = _dataset_record(loader, str(dataset), str(rk), str(fd), cache)
        if rec is None:
            entry.update(status="locator_fail",
                         reason=f"백데이터 {dataset}에서 {rk}의 {fd} 값을 찾을 수 없습니다.")
            out.append(entry)
            continue
        bv = rec.get("value")
        bvt = rec.get("value_text")
        entry["backdata_value"] = bv
        entry["source"] = rec.get("source") or {}
        entry["to_doc"] = "" if bv is None else str(bv)
        entry["to_backdata"] = str(doc_val).replace(",", "").strip()
        unit = b.get('unit')
        if unit is not None:
            from decimal import Decimal, InvalidOperation
            try:
                multiplier = Decimal(str(_UNIT_MULT.get(unit, unit)))
                if multiplier <= 0:
                    raise InvalidOperation
                entry['to_doc'] = format(Decimal(str(bv).replace(',', '')) / multiplier, 'f')
                if _num(doc_val) is not None:
                    entry['to_backdata'] = format(Decimal(str(doc_val).replace(',', '')) * multiplier, 'f')
            except (InvalidOperation, ValueError, TypeError):
                entry['apply_error'] = '단위와 숫자 형식을 확인한 뒤 반영하세요.'
        try:
            parts = str(rk).split("|")
            if len(parts) >= 3:
                entry["period"] = parts[2]
            rec_all = (((cache.get(str(dataset)) or {}).get("records") or {})
                       .get(str(rk)) or {})
            for lf in ("label_kor", "note", "source_accounts", "label"):
                lv = rec_all.get(lf)
                if isinstance(lv, dict):
                    lv = lv.get("value")
                if isinstance(lv, str) and lv.strip():
                    entry["label"] = lv.strip()
                    break
        except Exception:
            pass
        nd = norm_value(doc_val)
        if nd and (nd == norm_value(bv)
                   or (bvt is not None and nd == norm_value(bvt))):
            entry["status"] = "match"
        else:
            ok, mult = unit_compare(doc_val, bv, b.get("unit"))
            if ok:
                entry["status"] = "match"
                if mult and mult != 1:
                    entry["unit_multiplier"] = mult
            else:
                entry["status"] = "drift"
        out.append(entry)
    return out
