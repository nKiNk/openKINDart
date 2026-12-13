from __future__ import annotations

import io
import os
import zipfile
from pathlib import Path

DOC_URL = "https://opendart.fss.or.kr/api/document.xml"


def _http_get(url: str, timeout: int = 60) -> bytes:
    from core.dart.client import request_url
    return request_url(url, timeout)


def build_fixture(rcpno: str, cache_dir: str | Path, api_key: str | None = None,
                  allow_html: bool = True, port: bool = False) -> Path:
    build_fixture.last_port = None
    rcpno = "".join(c for c in str(rcpno) if c.isdigit())
    if len(rcpno) != 14:
        raise ValueError(f"rcpNo 형식 오류: {rcpno!r}")
    cache_dir = Path(cache_dir)
    cache_dir.mkdir(parents=True, exist_ok=True)
    out = cache_dir / f"{rcpno}.dsd"
    if out.exists() and out.stat().st_size > 0:
        return out

    from core.dart.client import keys
    key = ",".join(keys(api_key))
    if not key:
        raise RuntimeError("OPENDART_API_KEY 필요 (opendart.fss.or.kr 발급)")
    raw = _http_get(f"{DOC_URL}?crtfc_key={key}&rcept_no={rcpno}")
    if not zipfile.is_zipfile(io.BytesIO(raw)):
        raise RuntimeError(f"원본 응답이 zip 이 아님(키/rcpNo 확인): {raw[:120]!r}")

    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        names = [i.filename for i in z.infolist() if not i.is_dir()]
        xmls = [n for n in names if n.lower().endswith(".xml")]
        if not xmls:
            raise RuntimeError(f"원본 zip 에 XML 없음: {names}")
        main = next((n for n in xmls if Path(n).stem == rcpno), xmls[0])
        contents = z.read(main)
        extras = {n: z.read(n) for n in names if n != main}

    from core.codec.dsd_meta import (build_meta_xml, check_openable,
                                     is_dsd_markup, normalize_from_opendart)

    html_doc = not is_dsd_markup(contents)
    if html_doc and not allow_html:
        raise RuntimeError(
            "이 공시는 DART 편집기 서식(.dsd)이 아니라 HTML 형식입니다 — "
            "거래소(KRX) 경유 공시가 여기 해당합니다. "
            "DART 웹에서 원문을 확인하세요: "
            f"https://dart.fss.or.kr/dsaf001/main.do?rcpNo={rcpno}")

    if html_doc:
        build_fixture.last_kind = "html"
    else:
        build_fixture.last_kind = "dsd"
        contents = normalize_from_opendart(contents)

    img_names = [Path(n).name for n in extras
                 if Path(n).suffix.lower() in (".jpg", ".jpeg", ".png", ".gif", ".bmp")]
    if port and not html_doc:
        from core.codec import dsd_linebreaks, dsd_port
        source = contents.decode("utf-8", "replace")
        try:
            source, breaks = dsd_linebreaks.restore(source, dsd_linebreaks.viewer_pages(rcpno))
        except Exception as e:
            breaks = {"breaks": 0, "missed": 0, "error": f"{type(e).__name__}: {e}"[:160]}
        ported, pinfo = dsd_port.port(source, set(img_names))
        contents = ported.encode("utf-8")
        build_fixture.last_port = {**pinfo, "line_breaks": breaks}
    try:
        meta = build_meta_xml(contents.decode("utf-8", errors="replace"), img_names or None)
    except Exception:
        if not html_doc:
            raise
        meta = b"<?xml version=\"1.0\" encoding=\"utf-8\"?><meta/>"

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zo:
        zo.writestr("contents.xml", contents)
        zo.writestr("meta.xml", meta)
        for n, b in extras.items():
            zo.writestr(Path(n).name, b)
    data = buf.getvalue()

    problems = [] if html_doc else check_openable(data)
    if problems:
        raise RuntimeError("생성한 .dsd 가 편집기 요건을 못 갖춤: " + "; ".join(problems))
    out.write_bytes(data)
    if build_fixture.last_port is not None:
        import json
        try:
            out.with_name(f".{out.stem}.port.json").write_text(
                json.dumps(build_fixture.last_port, ensure_ascii=False, indent=1), encoding="utf-8")
        except OSError:
            pass
    return out
