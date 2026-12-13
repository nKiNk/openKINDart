from __future__ import annotations

import re
import struct
import zlib

_IMG_RE = re.compile(r"<IMG\b[^>]*>", re.I)
_SRC_RE = re.compile(r"""\b(?:SRC|HREF|FILE|ASRC)\s*=\s*["']([^"']+)["']""", re.I)
_INS_RE = re.compile(r"<INSERTION\b", re.I)
_ENC_RE = re.compile(rb'encoding\s*=\s*["\']([\w\-]+)["\']', re.I)


def _entries(buf: bytes) -> list[dict]:
    start = max(0, len(buf) - (22 + 65535))
    eocd = buf.rfind(b"PK\x05\x06", start)
    if eocd < 0:
        raise ValueError("EOCD 없음 — ZIP 아님")
    total = struct.unpack_from("<H", buf, eocd + 10)[0]
    off = struct.unpack_from("<I", buf, eocd + 16)[0]
    out = []
    for _ in range(total):
        if buf[off:off + 4] != b"PK\x01\x02":
            break
        (flag, method, _t, _d, crc, csize, usize, nlen, xlen, clen,
         _disk, _iattr, _eattr, lho) = struct.unpack_from("<HHHHIIIHHHHHII", buf, off + 8)
        name = buf[off + 46:off + 46 + nlen]
        lnlen, lxlen = struct.unpack_from("<HH", buf, lho + 26)
        lend = lho + 30 + lnlen + lxlen + csize
        out.append({"name": name, "flag": flag, "method": method, "csize": csize,
                    "usize": usize, "crc": crc, "local": buf[lho:lend],
                    "data_off": lho + 30 + lnlen + lxlen})
        off += 46 + nlen + xlen + clen
    return out


def _decode_name(nm: bytes, flag: int) -> str:
    if flag & 0x800:
        try:
            return nm.decode("utf-8")
        except UnicodeDecodeError:
            pass
    for cs in ("cp949", "utf-8", "cp437"):
        try:
            return nm.decode(cs)
        except UnicodeDecodeError:
            continue
    return nm.decode("latin-1")


def _read_entry(buf: bytes, e: dict) -> bytes:
    raw = buf[e["data_off"]:e["data_off"] + e["csize"]]
    if e["method"] == 8:
        return zlib.decompress(raw, -15)
    return raw


def contents_of(buf: bytes) -> tuple[bytes, str]:
    for e in _entries(buf):
        nm = _decode_name(e["name"], e["flag"])
        if nm.lower().endswith("contents.xml"):
            return _read_entry(buf, e), nm
    raise ValueError("contents.xml 엔트리 없음")


def declared_encoding(contents: bytes) -> str:
    m = _ENC_RE.search(contents[:400])
    return (m.group(1).decode("ascii").lower() if m else "utf-8")


def decode_strict(contents: bytes) -> str:
    enc = declared_encoding(contents)
    return contents.decode("cp949" if enc in ("euc-kr", "ks_c_5601-1987", "cp949") else enc)


_IMG_INNER_RE = re.compile(r"<IMG\b([^>]*)>([^<]*)</IMG>", re.I)


def image_refs(text: str) -> list[str]:
    refs = []
    for m in _IMG_INNER_RE.finditer(text):
        a = _SRC_RE.search(m.group(1))
        name = (a.group(1) if a else m.group(2)).strip()
        if name:
            refs.append(name)
    for tag in _IMG_RE.findall(text):
        m = _SRC_RE.search(tag)
        if m and m.group(1).strip() not in refs:
            refs.append(m.group(1).strip())
    return refs


def verify_image_refs(buf: bytes) -> dict:
    contents, _ = contents_of(buf)
    text = decode_strict(contents)
    names = {_decode_name(e["name"], e["flag"]).rsplit("/", 1)[-1]
             for e in _entries(buf)}
    refs = image_refs(text)
    missing = [r for r in refs if r.rsplit("/", 1)[-1] not in names]
    return {"ok": not missing, "refs": len(refs), "missing": missing}


def verify_images(orig: bytes, out: bytes) -> dict:
    a = [e for e in _entries(orig) if not _decode_name(e["name"], e["flag"]).lower().endswith("contents.xml")]
    b = [e for e in _entries(out) if not _decode_name(e["name"], e["flag"]).lower().endswith("contents.xml")]
    names_match = [e["name"] for e in a] == [e["name"] for e in b[:len(a)]]
    newly = sum(1 for x, y in zip(a, b) if (y["flag"] & 0x800) and not (x["flag"] & 0x800))
    newly += sum(1 for y in b[len(a):] if y["flag"] & 0x800)
    def _same(x, y):
        if x["local"] == y["local"]:
            return True
        if x["flag"] != y["flag"] or not _decode_name(x["name"], x["flag"]).lower().endswith("meta.xml"):
            return False
        try:
            mx, my = _read_entry(orig, x), _read_entry(out, y)
        except Exception:
            return False
        norm = lambda m: re.sub(rb'(<FILE-INFO\b[^>]*?\bsize=")\d*(")', rb"\1\2", m)
        return norm(mx) == norm(my)
    local_same = names_match and all(_same(x, y) for x, y in zip(a, b))
    return {"ok": names_match and newly == 0 and local_same,
            "filename_bytes_match": names_match, "newly_0x800": newly,
            "local_blocks_same": local_same, "n": len(a), "added": max(0, len(b) - len(a))}


def audit(orig: bytes, out: bytes) -> dict:
    hard, soft = [], []
    try:
        vi = verify_images(orig, out)
        if not vi["ok"]:
            hard.append(f"이미지 엔트리 손상(이름/플래그/바이트): {vi}")
    except Exception as e:
        hard.append(f"zip 구조 검사 실패: {e}")
    try:
        c0, _ = contents_of(orig)
        c1, _ = contents_of(out)
        e0, e1 = declared_encoding(c0), declared_encoding(c1)
        if e0 != e1:
            hard.append(f"인코딩 선언 변경: {e0} → {e1}")
        try:
            t0 = decode_strict(c0)
        except UnicodeDecodeError:
            t0 = None
        try:
            t1 = decode_strict(c1)
        except UnicodeDecodeError as e:
            hard.append(f"본문이 선언 인코딩으로 디코드되지 않음: {e}")
            t1 = None
        if t0 is not None and t1 is not None:
            n0, n1 = len(_INS_RE.findall(t0)), len(_INS_RE.findall(t1))
            if n1 < n0:
                hard.append(f"단위서식 자리(INSERTION) 소실: {n0} → {n1}")
            if ("<DOCUMENT-HEADER" in t0) and ("<DOCUMENT-HEADER" not in t1):
                hard.append("DOCUMENT-HEADER 래퍼 소실")
            if ("\r\n" in t0) and ("\r\n" not in t1) and ("\n" in t1):
                soft.append("개행이 CRLF 에서 LF 로 바뀜")
        vr = verify_image_refs(out)
        if not vr["ok"]:
            hard.append(f"본문 이미지 참조가 zip 에 없음: {vr['missing'][:3]}")
    except Exception as e:
        hard.append(f"본문 검사 실패: {e}")
    return {"ok": not hard, "hard": hard, "soft": soft}
