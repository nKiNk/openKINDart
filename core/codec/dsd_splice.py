# -*- coding: utf-8 -*-
from __future__ import annotations
import re
import struct
import zlib
from pathlib import Path

_LFH = b"PK\x03\x04"
_CDH = b"PK\x01\x02"
_EOCD = b"PK\x05\x06"


def _find_eocd(buf: bytes) -> int:
    start = max(0, len(buf) - (22 + 65535))
    idx = buf.rfind(_EOCD, start)
    if idx < 0:
        raise ValueError("EOCD(중앙디렉터리 끝) 레코드를 찾지 못했습니다 — 유효한 ZIP 이 아님")
    return idx


def _parse_central(buf: bytes):
    eocd = _find_eocd(buf)
    total = struct.unpack_from("<H", buf, eocd + 10)[0]
    cd_off = struct.unpack_from("<I", buf, eocd + 16)[0]
    entries = []
    p = cd_off
    for _ in range(total):
        if buf[p:p + 4] != _CDH:
            raise ValueError("중앙디렉터리 레코드 손상")
        (flag, method, crc, csize, usize) = struct.unpack_from("<HH", buf, p + 8) + \
            struct.unpack_from("<III", buf, p + 16)
        nlen, elen, clen = struct.unpack_from("<HHH", buf, p + 28)
        disk, iattr = struct.unpack_from("<HH", buf, p + 34)
        eattr, lho = struct.unpack_from("<II", buf, p + 38)
        name = buf[p + 46:p + 46 + nlen]
        extra = buf[p + 46 + nlen:p + 46 + nlen + elen]
        comment = buf[p + 46 + nlen + elen:p + 46 + nlen + elen + clen]
        entries.append(dict(flag=flag, method=method, crc=crc, csize=csize, usize=usize,
                            name=name, extra=extra, comment=comment, iattr=iattr,
                            eattr=eattr, lho=lho, date=struct.unpack_from("<HH", buf, p + 12)))
        p += 46 + nlen + elen + clen
    return entries


def _local_block(buf: bytes, ent: dict) -> bytes:
    o = ent["lho"]
    if buf[o:o + 4] != _LFH:
        raise ValueError("로컬 파일 헤더 손상: " + repr(ent["name"][:20]))
    nlen, elen = struct.unpack_from("<HH", buf, o + 26)
    data_start = o + 30 + nlen + elen
    end = data_start + ent["csize"]
    if ent["flag"] & 0x08:
        dd = buf[end:end + 4]
        end += (16 if dd == b"PK\x07\x08" else 12)
    return buf[o:end]


_BOM = b"\xef\xbb\xbf"
_SIZE_RE = re.compile(rb'(<FILE-INFO\b[^>]*?\bsize=")(\d+)(")')


def splice_contents(src_bytes: bytes, new_contents: bytes,
                    contents_name: bytes | None = None) -> bytes:
    is_meta = isinstance(contents_name, bytes) and contents_name.lower().endswith(b"meta.xml")
    if new_contents.startswith(_BOM) and not is_meta:
        new_contents = new_contents[len(_BOM):]
    if not is_meta:
        try:
            from core.codec.dsd_meta import fix_xml_text
            fixed, n = fix_xml_text(new_contents.decode("utf-8"))
            if n:
                new_contents = fixed.encode("utf-8")
        except UnicodeDecodeError:
            pass
    out = _splice(src_bytes, new_contents, contents_name)
    if isinstance(contents_name, bytes) and contents_name.lower().endswith(b"meta.xml"):
        return out
    try:
        meta_ent = next(e for e in _parse_central(out) if e["name"].lower().endswith(b"meta.xml"))
        import zipfile as _zf, io as _io
        meta = _zf.ZipFile(_io.BytesIO(out)).read(meta_ent["name"].decode("cp437"))
    except Exception:
        return out
    m = _SIZE_RE.search(meta)
    if m and int(m.group(2)) != len(new_contents):
        meta = meta[:m.start(2)] + str(len(new_contents)).encode() + meta[m.end(2):]
        out = _splice(out, meta, meta_ent["name"])
    return out


def _splice(src_bytes: bytes, new_contents: bytes,
            contents_name: bytes | None = None) -> bytes:
    entries = _parse_central(src_bytes)
    def _decodes(nm: bytes):
        for cs in ("utf-8", "cp949", "cp437"):
            try:
                return nm.decode(cs)
            except Exception:
                continue
        return None

    def is_contents(nm: bytes) -> bool:
        if isinstance(contents_name, bytes):
            return nm == contents_name
        if isinstance(contents_name, str):
            return _decodes(nm) == contents_name or nm.decode("ascii", "ignore") == contents_name
        return nm.lower().endswith(b"contents.xml")
    if not any(is_contents(e["name"]) for e in entries):
        raise ValueError("contents.xml 엔트리를 찾지 못했습니다")

    out = bytearray()
    central = bytearray()
    for e in entries:
        lho_new = len(out)
        if is_contents(e["name"]):
            comp = zlib.compressobj(9, zlib.DEFLATED, -15)
            body = comp.compress(new_contents) + comp.flush()
            crc = zlib.crc32(new_contents) & 0xffffffff
            method, csize, usize, flag = 8, len(body), len(new_contents), e["flag"] & ~0x08
            dtime, ddate = e["date"]
            out += _LFH + struct.pack("<HHHHHIIIHH", 20, flag, method, dtime, ddate,
                                      crc, csize, usize, len(e["name"]), len(e["extra"]))
            out += e["name"] + e["extra"] + body
            cflag, cmethod, ccrc, ccsize, cusize = flag, method, crc, csize, usize
        else:
            out += _local_block(src_bytes, e)
            cflag, cmethod, ccrc, ccsize, cusize = e["flag"], e["method"], e["crc"], e["csize"], e["usize"]
        dtime, ddate = e["date"]
        central += _CDH + struct.pack("<HHHHHHIIIHHHHHII",
                                      20, 20, cflag, cmethod, dtime, ddate, ccrc, ccsize, cusize,
                                      len(e["name"]), len(e["extra"]), len(e["comment"]),
                                      0, e["iattr"], e["eattr"], lho_new)
        central += e["name"] + e["extra"] + e["comment"]

    cd_off = len(out)
    out += central
    out += _EOCD + struct.pack("<HHHHIIH", 0, 0, len(entries), len(entries),
                               len(central), cd_off, 0)
    return bytes(out)


def splice_contents_file(src_path: str, out_path: str, new_contents: bytes,
                         contents_name: bytes | None = None) -> None:
    with open(src_path, "rb") as f:
        src = f.read()
    result = splice_contents(src, new_contents, contents_name)
    with open(out_path, "wb") as f:
        f.write(result)


def verify_images(src_path: str, out_path: str) -> dict:
    so = Path(src_path).read_bytes()
    oo = Path(out_path).read_bytes()
    sl = _parse_central(so); ol = _parse_central(oo)
    es = {e["name"]: e for e in sl}; eo = {e["name"]: e for e in ol}
    names_match = set(es) == set(eo)
    newly = sum(1 for a, b in zip(sl, ol)
                if (b["flag"] & 0x800) and not (a["flag"] & 0x800))
    n = k = 0
    for nm, e in es.items():
        if nm.lower().endswith(b"contents.xml"):
            continue
        n += 1
        oe = eo.get(nm)
        if oe is not None and _local_block(so, e) == _local_block(oo, oe):
            k += 1
    ok = names_match and newly == 0 and k == n
    return dict(ok=ok, filename_bytes_match=names_match, newly_0x800=newly,
                noncontents_identical="%d/%d" % (k, n))


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser(description="DSD contents 엔트리 안전 스플라이스/검증")
    sub = ap.add_subparsers(dest="cmd", required=True)
    v = sub.add_parser("verify"); v.add_argument("src"); v.add_argument("out")
    a = ap.parse_args()
    if a.cmd == "verify":
        print(verify_images(a.src, a.out))


def add_entries(src_bytes: bytes, new_entries: list[tuple[bytes, bytes]]) -> bytes:
    entries = _parse_central(src_bytes)
    have = {e["name"] for e in entries}
    for nm, _ in new_entries:
        if nm in have:
            raise ValueError(f"엔트리가 이미 있습니다: {nm!r}")
    out = bytearray()
    central = bytearray()
    for e in entries:
        lho_new = len(out)
        out += _local_block(src_bytes, e)
        dtime, ddate = e["date"]
        central += _CDH + struct.pack("<HHHHHHIIIHHHHHII",
                                      20, 20, e["flag"], e["method"], dtime, ddate, e["crc"],
                                      e["csize"], e["usize"], len(e["name"]), len(e["extra"]),
                                      len(e["comment"]), 0, e["iattr"], e["eattr"], lho_new)
        central += e["name"] + e["extra"] + e["comment"]
    import time as _t
    lt = _t.localtime()
    dtime = (lt.tm_hour << 11) | (lt.tm_min << 5) | (lt.tm_sec // 2)
    ddate = ((lt.tm_year - 1980) << 9) | (lt.tm_mon << 5) | lt.tm_mday
    for nm, data in new_entries:
        lho_new = len(out)
        comp = zlib.compressobj(9, zlib.DEFLATED, -15)
        body = comp.compress(data) + comp.flush()
        crc = zlib.crc32(data) & 0xffffffff
        out += _LFH + struct.pack("<HHHHHIIIHH", 20, 0, 8, dtime, ddate, crc, len(body), len(data),
                                  len(nm), 0)
        out += nm + body
        central += _CDH + struct.pack("<HHHHHHIIIHHHHHII", 20, 20, 0, 8, dtime, ddate, crc,
                                      len(body), len(data), len(nm), 0, 0, 0, 0, 0, lho_new)
        central += nm
    n = len(entries) + len(new_entries)
    cd_off = len(out)
    out += central
    out += _EOCD + struct.pack("<HHHHIIH", 0, 0, n, n, len(central), cd_off, 0)
    return bytes(out)
