from __future__ import annotations

import fnmatch
import re

COMMENT_RE = re.compile(r"<COMMENT>(.*?)</COMMENT>", re.S)
LIBLIST_RE = re.compile(r"<LIBRARYLIST>(.*?)</LIBRARYLIST>", re.S)
TITLE_RE = re.compile(r"<(?:TITLE|COVER-TITLE)\b([^>]*)>(.*?)</(?:TITLE|COVER-TITLE)>", re.S)


def _plain(s: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", s or "")).strip()


def _contents(dsd_bytes: bytes) -> tuple[str, dict]:
    from core.codec import dsd_codec as dc
    got = dc.extract_dsd_bytes(dsd_bytes)
    return got["contents"].decode("utf-8", errors="replace"), got


def match_pattern(pattern: str, filename: str) -> bool:
    pt = pattern.split("#", 1)[1] if "#" in pattern else pattern
    fn = filename.split("#", 1)[1] if "#" in filename else filename
    return fnmatch.fnmatch(fn, pt)


def _note_map(xml: str) -> dict:
    out: dict = {}
    for m in re.finditer(r"<NOTE\b[^>]*AASSOCNOTE=\"([^\"]+)\"[^>]*>(.*?)</NOTE>", xml, re.S):
        out[m.group(1)] = _plain(m.group(2))
    return out


def list_insertions(dsd_bytes: bytes) -> list[dict]:
    from core.codec import dsd_port
    xml, _ = _contents(dsd_bytes)
    notes = _note_map(xml)
    titles = [(m.start(), (re.search(r'AASSOCNOTE="([^"]+)"', m.group(1)) or [None, ""])[1],
               _plain(m.group(2))) for m in TITLE_RE.finditer(xml)]
    out = []
    for i, n in enumerate(dsd_port.slot_nodes(xml)):
        inner = n.inner(xml)
        cut = min([k for k in (inner.find("<LIBRARY>"), inner.find("<LIBRARY "), inner.find("<INSERTION")) if k >= 0]
                  or [len(inner)])
        head = inner[:cut]
        cm = COMMENT_RE.search(head)
        ll = LIBLIST_RE.search(head)
        sec_aid, sec_title = "", ""
        for pos, aid, title in titles:
            if pos > n.start:
                break
            sec_aid, sec_title = aid, title
        inside = [{"k": k, "file": dsd_port.unit_stem(x, xml),
                   "name": re.sub(r"^[0-9_]+", "", dsd_port.unit_stem(x, xml)).strip() or dsd_port.unit_stem(x, xml)}
                  for k, x in enumerate(dsd_port.slot_units(n, xml))]
        pattern = (ll.group(1) or "").strip() if ll else ""
        out.append({"idx": i, "comment": _plain(cm.group(1)) if cm else "",
                    "pattern": pattern,
                    "section": sec_title, "aid": sec_aid,
                    "note": notes.get(sec_aid, ""),
                    "kind": "slot" if pattern else "note",
                    "multi": n.attr("ADUPLICATION") == "Y",
                    "filled": bool(inside), "inside": inside})
    return out


def library_body(dsl_text: str) -> str:
    from core.codec import dsd_port
    try:
        return dsd_port.library_inner(dsl_text).strip()
    except ValueError:
        raise ValueError("단위서식에 <LIBRARY> 가 없습니다")


def insert_unit(dsd_bytes: bytes, idx: int, dsl_text: str, file_name: str = "") -> bytes | None:
    from core.codec import dsd_port
    xml, got = _contents(dsd_bytes)
    try:
        new_xml = dsd_port.insert_into_slot(xml, idx, library_body(dsl_text), file_name)
    except dsd_port.SlotFull:
        return None
    return _save(dsd_bytes, new_xml, got)


def remove_unit(dsd_bytes: bytes, idx: int, k: int) -> bytes:
    from core.codec import dsd_port
    xml, got = _contents(dsd_bytes)
    return _save(dsd_bytes, dsd_port.remove_from_slot(xml, idx, k), got)


def _save(dsd_bytes: bytes, new_xml: str, got: dict) -> bytes:
    from core.codec import dsd_splice
    return dsd_splice.splice_contents(dsd_bytes, new_xml.encode("utf-8"), contents_name=got.get("contents_name"))
