from __future__ import annotations

import re
import xml.etree.ElementTree as ET
import zipfile
from io import BytesIO

MAX_BLOCKS = 400
MAX_TABLE_ROWS = 200
MAX_CHARS = 2000


def _t(el) -> str:
    tag = el.tag
    return tag.rsplit("}", 1)[-1] if "}" in tag else tag


def _clean(s: str) -> str:
    return " ".join((s or "").split())


def _cap(blocks: list) -> tuple[list, bool]:
    return (blocks[:MAX_BLOCKS], len(blocks) > MAX_BLOCKS)


def docx_blocks(data: bytes) -> list[dict]:
    with zipfile.ZipFile(BytesIO(data)) as z:
        xml = z.read("word/document.xml")
    root = ET.fromstring(xml)
    body = next((e for e in root.iter() if _t(e) == "body"), root)
    out = []
    for el in list(body):
        name = _t(el)
        if name == "p":
            txt = _clean("".join(n.text or "" for n in el.iter() if _t(n) == "t"))
            if not txt:
                continue
            style = ""
            for s in el.iter():
                if _t(s) == "pStyle":
                    style = (s.get("{http://schemas.openxmlformats.org/"
                                   "wordprocessingml/2006/main}val") or "")
            kind = "head" if style.lower().startswith("heading") else "para"
            out.append({"type": kind, "text": txt[:MAX_CHARS]})
        elif name == "tbl":
            rows = []
            for tr in [e for e in el if _t(e) == "tr"]:
                cells = []
                for tc in [e for e in tr if _t(e) == "tc"]:
                    cells.append(_clean("".join(n.text or "" for n in tc.iter()
                                                if _t(n) == "t"))[:200])
                if cells:
                    rows.append(cells)
                if len(rows) >= MAX_TABLE_ROWS:
                    break
            if rows:
                out.append({"type": "table", "rows": rows})
    return out


def pptx_blocks(data: bytes) -> list[dict]:
    out = []
    with zipfile.ZipFile(BytesIO(data)) as z:
        names = sorted((n for n in z.namelist()
                        if re.fullmatch(r"ppt/slides/slide\d+\.xml", n)),
                       key=lambda n: int(re.search(r"(\d+)", n).group(1)))
        for i, n in enumerate(names, 1):
            root = ET.fromstring(z.read(n))
            lines = [_clean(e.text) for e in root.iter() if _t(e) == "t" and e.text]
            lines = [x for x in lines if x]
            out.append({"type": "head", "text": f"슬라이드 {i}"})
            for x in lines:
                out.append({"type": "para", "text": x[:MAX_CHARS]})
    return out


def hwpx_blocks(data: bytes) -> list[dict]:
    out = []
    with zipfile.ZipFile(BytesIO(data)) as z:
        secs = sorted(n for n in z.namelist()
                      if re.search(r"section\d+\.xml$", n, re.I))
        if not secs:
            secs = [n for n in z.namelist() if n.lower().endswith(".xml")
                    and "content" in n.lower()]
        for n in secs:
            root = ET.fromstring(z.read(n))
            inside = set()
            for el in root.iter():
                name = _t(el)
                if name == "tbl" and id(el) not in inside:
                    for d in el.iter():
                        inside.add(id(d))
                    rows = []
                    for tr in [e for e in el.iter() if _t(e) == "tr"]:
                        cells = [_clean("".join(x.text or "" for x in tc.iter()
                                                if _t(x) == "t"))[:200]
                                 for tc in [e for e in tr if _t(e) == "tc"]]
                        if cells:
                            rows.append(cells)
                        if len(rows) >= MAX_TABLE_ROWS:
                            break
                    if rows:
                        out.append({"type": "table", "rows": rows})
                elif name == "p" and id(el) not in inside:
                    txt = _clean("".join(x.text or "" for x in el.iter()
                                         if _t(x) == "t"))
                    if txt:
                        out.append({"type": "para", "text": txt[:MAX_CHARS]})
    return out


HWPTAG_PARA_HEADER = 0x042
HWPTAG_PARA_TEXT = 0x043
HWPTAG_PARA_CHAR_SHAPE = 0x044
HWPTAG_LIST_HEADER = 0x048
_HWP_EXT_CTRL = frozenset({1, 2, 3, 4, 5, 6, 7, 8, 9, 11, 12, 14, 15, 16, 17, 18,
                           21, 22, 23})


def _hwp_records(data: bytes):
    import struct
    import zlib
    import olefile

    if not olefile.isOleFile(BytesIO(data)):
        raise RuntimeError("HWP 5.0 형식이 아닙니다(구버전 .hwp 는 지원하지 않습니다).")
    ole = olefile.OleFileIO(BytesIO(data))
    try:
        head = ole.openstream("FileHeader").read()
        compressed = bool(head[36] & 0x01) if len(head) > 36 else True
        for entry in sorted((e for e in ole.listdir()
                             if len(e) > 1 and e[0] == "BodyText"), key=lambda e: e[1]):
            raw = ole.openstream(entry).read()
            if compressed:
                try:
                    raw = zlib.decompress(raw, -15)
                except Exception:
                    continue
            pos, n = 0, len(raw)
            while pos + 4 <= n:
                (hdr,) = struct.unpack_from("<I", raw, pos)
                tag, level, size = hdr & 0x3FF, (hdr >> 10) & 0x3FF, (hdr >> 20) & 0xFFF
                pos += 4
                if size == 0xFFF:
                    if pos + 4 > n:
                        break
                    (size,) = struct.unpack_from("<I", raw, pos)
                    pos += 4
                yield tag, level, raw[pos:pos + size]
                pos += size
    finally:
        ole.close()


def _hwp_text(body: bytes) -> str:
    import struct
    chars, i = [], 0
    while i + 1 < len(body):
        (code,) = struct.unpack_from("<H", body, i)
        if code in _HWP_EXT_CTRL:
            i += 16
            continue
        i += 2
        if code > 31:
            chars.append(chr(code))
        elif code in (10, 13, 9):
            chars.append(" ")
    return _clean("".join(chars))


def _grid(cells: list[dict]) -> list[list[str]]:
    if not cells:
        return []
    rows = max(c["row"] + c["rs"] for c in cells)
    cols = max(c["col"] + c["cs"] for c in cells)
    if rows > MAX_TABLE_ROWS or cols > 40:
        rows, cols = min(rows, MAX_TABLE_ROWS), min(cols, 40)
    g = [["" for _ in range(cols)] for _ in range(rows)]
    for c in cells:
        r, k = c["row"], c["col"]
        if 0 <= r < rows and 0 <= k < cols:
            g[r][k] = c["text"][:200]
    return g


def hwp_blocks(data: bytes) -> list[dict]:
    try:
        import olefile          # noqa: F401
    except Exception:
        raise RuntimeError(
            "한글 문서(.hwp)를 읽으려면 olefile 이 필요합니다 — 배포본에는 "
            "포함돼 있습니다. 소스로 실행 중이면 `pip install olefile` 하세요.")
    import struct

    out: list[dict] = []
    cells: list[dict] = []
    cur: dict | None = None
    cell_level = -1

    def flush_table():
        nonlocal cells
        g = _grid(cells)
        if g and any(any(c for c in row) for row in g):
            out.append({"type": "table", "rows": g})
        cells = []

    for tag, level, body in _hwp_records(data):
        if tag == HWPTAG_LIST_HEADER and len(body) >= 16:
            col, row, cs, rs = struct.unpack_from("<HHHH", body, 8)
            if cells and row == 0 and col == 0:
                flush_table()
            cur = {"col": col, "row": row, "cs": max(1, cs), "rs": max(1, rs),
                   "text": ""}
            cells.append(cur)
            cell_level = level
            continue
        if tag == HWPTAG_PARA_TEXT:
            txt = _hwp_text(body)
            if not txt:
                continue
            if cur is not None and level > cell_level:
                cur["text"] = (cur["text"] + " " + txt).strip()
            else:
                if cells:
                    flush_table()
                    cur, cell_level = None, -1
                out.append({"type": "para", "text": txt[:MAX_CHARS]})
            continue
        if cells and level <= cell_level and tag not in (HWPTAG_PARA_HEADER,
                                                         HWPTAG_PARA_CHAR_SHAPE):
            pass
    if cells:
        flush_table()
    return out


EXT_MAP = {".docx": docx_blocks, ".pptx": pptx_blocks,
           ".hwpx": hwpx_blocks, ".hwp": hwp_blocks}


def supported(ext: str) -> bool:
    return str(ext or "").lower() in EXT_MAP


def blocks_for(ext: str, data: bytes) -> dict:
    fn = EXT_MAP.get(str(ext or "").lower())
    if not fn:
        raise RuntimeError(f"미리보기를 만들지 않은 형식입니다: {ext}")
    got = fn(data)
    blocks, cut = _cap(got)
    return {"kind": "text", "blocks": blocks, "truncated": cut}
