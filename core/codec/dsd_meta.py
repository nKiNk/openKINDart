from __future__ import annotations

import re
import xml.sax.saxutils as _sx

EDITVER = "5.113"


def _attr(text: str, tag: str, attr: str) -> str:
    m = re.search(rf"<{tag}\b[^>]*\b{attr}\s*=\s*\"([^\"]*)\"", text)
    return m.group(1) if m else ""


def _text_of(text: str, tag: str) -> str:
    m = re.search(rf"<{tag}\b[^>]*>(.*?)</{tag}>", text, re.S)
    return (m.group(1).strip() if m else "")


def build_meta_xml(contents: str, images: list[str] | None = None) -> bytes:
    acode = _attr(contents, "DOCUMENT-NAME", "ACODE")
    docver = _text_of(contents, "FORMULA-VERSION") or ""
    regcik = _attr(contents, "COMPANY-NAME", "AREGCIK")
    regname = re.sub(r"<[^>]+>", "", _text_of(contents, "COMPANY-NAME")).strip()

    lines = [
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>',
        "<METAINFO>",
        f'\t<GENERATOR schema="dart4.xsd" editver="{EDITVER}"/>',
        f'\t<DOCUMENT-HEADER regcik="{_sx.escape(regcik, {chr(34): "&quot;"})}"'
        f' regname="{_sx.escape(regname, {chr(34): "&quot;"})}"/>',
        f'\t<DOCUMENT-INFO docver="{_sx.escape(docver)}" bsn-id="{acode}"'
        f' rpt-id="{acode}" doc-id="{acode}" iscorrection="N"/>',
        '\t<FILE-INFO date="" size="" rnnumber="" rncheck="" rnimgfile=""/>',
    ]
    if images:
        lines.append("\t<DOCUMENT-IMG-LIST>")
        for n in images:
            lines.append(f'\t\t<IMG filename="{_sx.escape(n, {chr(34): "&quot;"})}"/>')
        lines.append("\t</DOCUMENT-IMG-LIST>")
    lines.append("</METAINFO>")
    return ("\n".join(lines) + "\n").encode("utf-8")


HEADER_CHILDREN = ("SUMMARY", "COMPANY-NAME", "FORMULA-VERSION", "DOCUMENT-NAME")


def is_dsd_markup(contents: bytes) -> bool:
    head = contents[:4096].decode("utf-8", errors="replace").lstrip()
    if head[:200].lower().startswith(("<html", "<!doctype html")):
        return False
    return "<DOCUMENT" in head


_BARE_AMP = re.compile(r"&(?!(?:amp|lt|gt|quot|apos|#\d+|#x[0-9a-fA-F]+);)")
_BARE_ANGLE = re.compile(r"<(?![A-Za-z/!?])([^<>]*)>")
_BARE_LT = re.compile(r"<(?![A-Za-z/!?])")


def fix_xml_text(text: str) -> tuple[str, int]:
    n = len(_BARE_AMP.findall(text))
    if n:
        text = _BARE_AMP.sub("&amp;", text)
    k = len(_BARE_ANGLE.findall(text))
    if k:
        text = _BARE_ANGLE.sub(lambda m: "&lt;" + m.group(1) + "&gt;", text)
    j = len(_BARE_LT.findall(text))
    if j:
        text = _BARE_LT.sub("&lt;", text)
    return text, n + k + j


def xml_problem(text: str) -> str:
    import xml.etree.ElementTree as _ET
    body = re.sub(r"^\s*<\?xml[^>]*\?>", "", text.lstrip("\ufeff"))
    try:
        _ET.fromstring("<R>" + body + "</R>")
    except _ET.ParseError as e:
        line, col = getattr(e, "position", (0, 0))
        return f"문서 문법 오류(행 {line}, 열 {col}). 편집기가 열지 못함"
    return ""


def normalize_from_opendart(contents: bytes) -> bytes:
    text = contents.decode("utf-8", errors="replace")
    text = text.lstrip("\ufeff")

    text = text.replace("\r\n", "\n").replace("\n", "\r\n")

    if "<DOCUMENT-HEADER" not in text:
        start = text.find("<DOCUMENT-NAME")
        if start >= 0:
            end = -1
            for tag in HEADER_CHILDREN:
                i = text.find(f"</{tag}>")
                if i >= 0:
                    end = max(end, i + len(f"</{tag}>"))
            if end > start:
                text = (text[:start] + '<DOCUMENT-HEADER AEXT-CLASS="Y">\r\n'
                        + text[start:end] + "\r\n</DOCUMENT-HEADER>" + text[end:])

    text, _ = fix_xml_text(text)
    return text.encode("utf-8")


REQUIRED_META_TAGS = ("METAINFO", "GENERATOR", "DOCUMENT-INFO")


def check_openable(data: bytes) -> list[str]:
    import io
    import zipfile

    problems: list[str] = []
    try:
        z = zipfile.ZipFile(io.BytesIO(data))
    except Exception as e:
        return [f"zip 으로 열 수 없음: {e}"]
    names = z.namelist()
    bases = {n.rsplit("/", 1)[-1] for n in names}
    if "contents.xml" not in bases:
        problems.append("contents.xml 없음")
    if "meta.xml" not in bases:
        problems.append("meta.xml 없음 — DART 편집기가 문서를 열지 못한다")
        return problems
    try:
        meta = z.read(next(n for n in names if n.rsplit("/", 1)[-1] == "meta.xml")).decode("utf-8")
    except Exception as e:
        return problems + [f"meta.xml 읽기 실패: {e}"]
    for t in REQUIRED_META_TAGS:
        if f"<{t}" not in meta:
            problems.append(f"meta.xml 에 <{t}> 없음")
    if not _attr(meta, "DOCUMENT-INFO", "doc-id"):
        problems.append("meta.xml 의 doc-id 가 비어 있음")
    if not _attr(meta, "DOCUMENT-INFO", "docver"):
        problems.append("meta.xml 의 docver 가 비어 있음")

    try:
        cname = next(n for n in names if n.rsplit("/", 1)[-1] == "contents.xml")
        c = z.read(cname).decode("utf-8", errors="replace")
    except Exception as e:
        return problems + [f"contents.xml 읽기 실패: {e}"]
    if "<DOCUMENT-HEADER" not in c:
        problems.append("contents.xml 에 <DOCUMENT-HEADER> 래퍼 없음 — 편집기가 거부한다")
    lf_only = c.count("\n") - c.count("\r\n")
    if lf_only > c.count("\r\n"):
        problems.append("개행이 LF 위주 — 진본은 CRLF 다")
    if c.startswith("\ufeff"):
        problems.append("contents.xml 앞에 BOM — 편집기 저장본에는 없다")
    try:
        raw_len = z.getinfo(cname).file_size
        m = re.search(r'<FILE-INFO\b[^>]*?\bsize="(\d+)"', meta)
        if m and int(m.group(1)) != raw_len:
            problems.append(f"meta.xml FILE-INFO size({m.group(1)})가 contents.xml 크기({raw_len})와 다름")
    except Exception:
        pass
    xp = xml_problem(c)
    if xp:
        problems.append(xp)
    try:
        from core.codec import dsd_editor_checks as _ec
        problems += [x["message"] for x in _ec.problems(c)]
    except Exception:
        pass

    imgs = sorted(n.rsplit("/", 1)[-1] for n in names
                  if n.rsplit(".", 1)[-1].lower() in ("jpg", "jpeg", "png", "gif", "bmp"))
    if imgs and "<DOCUMENT-IMG-LIST" not in meta:
        problems.append(f"이미지 {len(imgs)}개가 있는데 meta.xml 에 DOCUMENT-IMG-LIST 없음")
    return problems
