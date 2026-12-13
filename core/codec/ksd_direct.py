from __future__ import annotations

import hashlib
import html
import re
from pathlib import Path

from core.codec import ksd_codec


def _sha(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def _labels(facts: list[dict], xfm_text: str | None) -> list[tuple[str, list]]:
    out = [(f["localname"], []) for f in facts]
    if not xfm_text:
        return out
    try:
        labs: dict[str, list] = {}
        for ln, lab, _o in ksd_codec._ordered_labels(xfm_text):
            labs.setdefault(ln, []).append(lab)
        opts: dict[str, list] = {}
        for f in ksd_codec.parse_xfm(xfm_text):
            opts.setdefault(f["localname"], []).append(f.get("options") or [])
        for i, f in enumerate(facts):
            ln = f["localname"]
            lq, oq = labs.get(ln), opts.get(ln)
            lab = (lq.pop(0) if len(lq) > 1 else lq[0]) if lq else ln
            op = (oq.pop(0) if len(oq) > 1 else oq[0]) if oq else []
            out[i] = (lab, op)
    except Exception:
        pass
    return out


def inspect(ksd_bytes: bytes, what: str = "all", query: str = "", xfm_text: str | None = None) -> dict:
    contents = ksd_codec.read_contents(ksd_bytes)
    facts = ksd_codec.extract_facts(contents)
    labels = _labels(facts, xfm_text)
    code = (re.search(r"<\w+:Form_(\d+)", contents) or [None, ""])[1]
    q = (query or "").strip()
    rows = []
    for i, (f, (lab, opts)) in enumerate(zip(facts, labels), 1):
        row = {"locator": f"k{i}", "code": f"{f['prefix']}:{f['localname']}", "label": lab,
               "value": html.unescape(f["value"])}
        if opts:
            row["options"] = opts
        if q and q not in row["code"] and q not in lab and q not in row["value"]:
            continue
        rows.append(row)
    return {"sha256": _sha(ksd_bytes), "kind": "ksd", "doc_code": code or None,
            "fields": rows if what in ("all", "fields") else [],
            "paragraphs": [], "repeats": [], "cover_text": "",
            "count": len(facts), "labels": "서식" if xfm_text else "요소 이름(서식 파일 없음)",
            "how": "dsd_edit changes=[{locator:'k12', value:'…'}] + 이 sha256. 값만 바꾸고 fact 를 더하거나 빼지 않는다."}


def apply(path: str | Path, changes: list[dict], expect_sha256: str | None = None,
          xfm_text: str | None = None) -> dict:
    p = Path(path)
    orig = p.read_bytes()
    before = _sha(orig)
    if expect_sha256 and expect_sha256.lower() != before:
        return {"ok": False, "applied": 0, "sha256": before,
                "errors": [{"code": "STALE", "message": "문서가 inspect 뒤에 바뀌었습니다. 다시 inspect 하세요"}]}
    contents = ksd_codec.read_contents(orig)
    facts = ksd_codec.extract_facts(contents)
    labels = _labels(facts, xfm_text)
    values = [f["value"] for f in facts]
    errors, changed = [], []
    for ch in changes:
        loc = str(ch.get("locator") or "").strip()
        m = re.fullmatch(r"k(\d+)", loc)
        if not m or not 1 <= int(m.group(1)) <= len(facts):
            errors.append({"code": "LOCATOR", "message": f"자리 {loc!r} 가 없습니다(k1~k{len(facts)})"})
            continue
        if "value" not in ch:
            errors.append({"code": "VALUE", "message": f"{loc}: value 가 없습니다"})
            continue
        i = int(m.group(1)) - 1
        new = "" if ch["value"] is None else str(ch["value"])
        if "<" in new or ">" in new:
            errors.append({"code": "VALUE", "message": f"{loc}: 값에 태그 문자(<, >)를 넣을 수 없습니다"})
            continue
        opts = labels[i][1]
        if opts and new:
            by_label = {str(o.get("label")): str(o.get("value")) for o in opts if o.get("label")}
            allowed = {str(o.get("value")) for o in opts}
            new = by_label.get(new, new)
            if new not in allowed:
                errors.append({"code": "OPTION", "message": f"{loc}: 선택지 값이 아닙니다 — "
                               + ", ".join(f"{o.get('value')}={o.get('label')}" for o in opts[:12])})
                continue
        old = html.unescape(values[i])
        if new != old:
            changed.append({"locator": loc, "code": f"{facts[i]['prefix']}:{facts[i]['localname']}",
                            "label": labels[i][0], "before": old, "after": new})
            values[i] = new
    if errors:
        return {"ok": False, "applied": 0, "sha256": before, "errors": errors}
    if not changed:
        return {"ok": True, "applied": 0, "sha256": before, "errors": [], "note": "바뀐 것이 없습니다"}
    out = ksd_codec.build_ksd(orig, values)
    again = ksd_codec.extract_facts(ksd_codec.read_contents(out))
    if len(again) != len(facts) or any(
            html.unescape(again[int(c["locator"][1:]) - 1]["value"]) != c["after"].strip() for c in changed):
        return {"ok": False, "applied": 0, "sha256": before,
                "errors": [{"code": "VERIFY", "message": "다시 읽은 값이 다릅니다. 쓰지 않았습니다"}]}
    from core import fsatomic
    fsatomic.write_bytes(p, out)
    return {"ok": True, "applied": len(changed), "sha256_before": before, "sha256": _sha(out),
            "changed": changed, "errors": []}
