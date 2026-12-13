# -*- coding: utf-8 -*-
from __future__ import annotations

import hashlib
import io
import os
import re
import sys
import tempfile
import zipfile
from pathlib import Path
from xml.dom import minidom

sys.path.insert(0, str(Path(__file__).resolve().parent))
try:
    from core.codec import dsd_splice
except ImportError:
    import dsd_splice
try:
    from core.revision import dsd_locator
except ImportError:
    import dsd_locator

__all__ = ["apply_change_set", "revision_info", "XSD_PATH"]

XSD_PATH = Path("C:/dart/Resource/Dtd/Dart4.xsd")

_DOCNAME_RE = re.compile(r"<DOCUMENT-NAME\b[^>]*>(.*?)</DOCUMENT-NAME>", re.S)


try:
    from core.codec import dsd_codec as _codec
except Exception:
    _codec = None


def _extract_contents(data: bytes) -> tuple[bytes, str]:
    if _codec is not None:
        info = _codec.extract_dsd_bytes(data)
        return info["contents"], info["contents_name"]
    contents = name = None
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        for zi in zf.infolist():
            base = zi.filename.replace("\\", "/").split("/")[-1].lower()
            if base == "contents.xml":
                return zf.read(zi.filename), zi.filename
            if (contents is None and base.startswith("contents")
                    and base.endswith(".xml")):
                contents, name = zf.read(zi.filename), zi.filename
    if contents is None:
        raise ValueError("contents.xml 없음 (.dsd 형식 아님)")
    return contents, name


def _decode_contents(raw: bytes) -> tuple[str, str]:
    if _codec is not None:
        return _codec.decode_contents(raw)
    enc = "euc-kr" if b"euc-kr" in raw[:120].lower() else "utf-8"
    return raw.decode(enc, "replace"), enc


def _encode_value(v: str) -> str:
    v = v.replace("\r\n", "\n").replace("\r", "\n").replace("\n", "&cr;")
    return v.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _err(code: str, message: str, **extra) -> dict:
    e = {"code": code, "message": message}
    e.update(extra)
    return {"ok": False, "bytes": None, "sha256": None, "diff": [],
            "verification": None, "error": e}


def _sha256(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def _verify_images_bytes(src_bytes: bytes, out_bytes: bytes) -> dict:
    ps = po = None
    try:
        with tempfile.NamedTemporaryFile(suffix=".dsd", delete=False) as f:
            f.write(src_bytes)
            ps = f.name
        with tempfile.NamedTemporaryFile(suffix=".dsd", delete=False) as f:
            f.write(out_bytes)
            po = f.name
        return dsd_splice.verify_images(ps, po)
    finally:
        for p in (ps, po):
            if p:
                try:
                    os.unlink(p)
                except OSError:
                    pass


def _xsd_check(base_contents: bytes, new_contents: bytes) -> dict:
    if not XSD_PATH.exists():
        return {"status": "skip", "reason": "Dart4.xsd 없음"}
    try:
        from lxml import etree
    except Exception:
        return {"status": "skip", "reason": "lxml 없음"}
    try:
        schema = etree.XMLSchema(etree.parse(str(XSD_PATH)))
    except Exception as e:
        return {"status": "skip", "reason": f"XSD 로드 실패: {e}"}

    def _valid(b: bytes):
        try:
            return bool(schema.validate(etree.fromstring(b))), None
        except Exception as e:
            return False, str(e)

    base_ok, _ = _valid(base_contents)
    new_ok, new_err = _valid(new_contents)
    status = "pass" if new_ok else ("skip" if not base_ok else "fail")
    out = {"status": status, "base_valid": base_ok, "new_valid": new_ok}
    if not new_ok:
        out["detail"] = new_err or str(schema.error_log.last_error)
        if not base_ok:
            out["reason"] = "기준 문서도 XSD 불합격 — 회귀 아님(skip 처리)"
    return out


def apply_change_set(base_bytes: bytes, changes: list[dict], actor: str = "",
                     expected_sha256: str | None = None) -> dict:
    base_sha = _sha256(base_bytes)
    if expected_sha256 and expected_sha256.lower() != base_sha:
        return _err("BASE_MISMATCH",
                    "기준 DSD sha256 불일치 (expected %s… != actual %s…)"
                    % (expected_sha256[:12], base_sha[:12]),
                    expected=expected_sha256, actual=base_sha)
    if not changes:
        return _err("EMPTY_CHANGES", "변경 항목이 없습니다")

    try:
        contents, contents_name = _extract_contents(base_bytes)
    except Exception as e:
        return _err("VALIDATION_FAILED", "기준 DSD 해석 실패: %s" % e)
    text, enc = _decode_contents(contents)

    resolved: list[tuple[dict, dict, str]] = []
    diff: list[dict] = []
    for i, ch in enumerate(changes):
        loc = ch.get("locator") or {}
        nv = ch.get("new_value")
        if nv is None:
            return _err("VALIDATION_FAILED",
                        "changes[%d] 에 new_value 없음" % i, index=i)
        try:
            r = dsd_locator.resolve(text, loc)
        except dsd_locator.LocatorError as e:
            return _err(e.code, "changes[%d]: %s" % (i, e), index=i, locator=loc)
        resolved.append((r, loc, str(nv)))
        diff.append({"locator": loc, "cell_id": r["cell_id"],
                     "acode": r["acode"] or r["aunit"], "tag": r["tag"],
                     "old": r["current_value"], "new": str(nv)})

    ordered = sorted(resolved, key=lambda x: x[0]["start"])
    for (a, la, _), (b, lb, _) in zip(ordered, ordered[1:]):
        if b["start"] < a["end"] or a["cell_id"] == b["cell_id"]:
            return _err("LOCATOR_AMBIGUOUS",
                        "두 change 가 같은/겹치는 구간을 대상으로 함: %s vs %s"
                        % (a["cell_id"], b["cell_id"]), locators=[la, lb])

    new_text = text
    for r, _loc, nv in sorted(resolved, key=lambda x: -x[0]["start"]):
        encoded = _encode_value(nv)
        if r["self_closing"]:
            open_tag = r["open_tag"][:-2].rstrip() + ">"
            rep = open_tag + encoded + "</%s>" % r["tag"]
            new_text = (new_text[:r["element_start"]] + rep
                        + new_text[r["element_end"]:])
        else:
            new_text = new_text[:r["start"]] + encoded + new_text[r["end"]:]

    new_contents = new_text.encode(enc)

    try:
        minidom.parseString(new_contents)
        well_formed = True
    except Exception as e:
        return _err("VALIDATION_FAILED", "치환 결과 XML 파싱 실패: %s" % e)

    try:
        out_bytes = dsd_splice.splice_contents(base_bytes, new_contents,
                                               contents_name=contents_name)
    except Exception as e:
        return _err("VALIDATION_FAILED", "재패키징 실패: %s" % e)

    images = _verify_images_bytes(base_bytes, out_bytes)
    verification = {"well_formed": well_formed, "images_ok": images,
                    "xsd": _xsd_check(contents, new_contents)}
    if not images.get("ok"):
        res = _err("VALIDATION_FAILED", "verify_images 실패: %r" % (images,))
        res["verification"] = verification
        return res
    if verification["xsd"].get("status") == "fail":
        res = _err("VALIDATION_FAILED",
                   "XSD 검증 실패: %s" % verification["xsd"].get("detail"))
        res["verification"] = verification
        return res

    return {"ok": True, "bytes": out_bytes, "sha256": _sha256(out_bytes),
            "base_sha256": base_sha, "actor": actor, "diff": diff,
            "verification": verification, "error": None}


def revision_info(dsd_bytes: bytes) -> dict:
    out = {"sha256": _sha256(dsd_bytes), "doc_name": None, "cell_count": None}
    try:
        contents, _ = _extract_contents(dsd_bytes)
        text, _ = _decode_contents(contents)
    except Exception:
        return out
    m = _DOCNAME_RE.search(text)
    if m:
        out["doc_name"] = dsd_locator._clean_inner(m.group(1))
    out["cell_count"] = len(dsd_locator.scan(text).cells)
    return out
