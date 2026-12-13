from __future__ import annotations

import base64
from pathlib import Path

from fastapi import APIRouter, Body, HTTPException

from core.viewer import dsd_loader, renderer
from server.api.works import _load, _resolve_doc_path, _resolve_work_rel, before_document, diff_bases, _save

router = APIRouter(prefix="/api/works", tags=["viewer"])


def _ksd_fields(p) -> int:
    try:
        import re
        import zipfile
        with zipfile.ZipFile(p) as z:
            x = z.read("contents.xml").decode("utf-8", errors="replace")
        return len(re.findall(r'contextRef="', x))
    except Exception:
        return 0


def _doc_sha_v(p):
    from server.api.edit import _doc_sha
    return _doc_sha(p)


_FORM_NOTES: dict[str, str] = {}


def _form_notes_for(xml_text: str) -> str | None:
    if "AASSOCNOTE" not in xml_text or "<NOTE " in xml_text or "<NOTE>" in xml_text:
        return None
    try:
        from core.codec import dsd_codec as _dc
        from core.forms import store as _fs
        code = _dc.doc_code(xml_text)
        if not code:
            return None
        if code not in _FORM_NOTES:
            got = _fs.load_dst(code)
            if not got:
                _fs.fetch_dart(code)
                got = _fs.load_dst(code)
            if not got:
                return None
            _FORM_NOTES[code] = got[0].decode("utf-8", "replace").lstrip("\ufeff")
        return _FORM_NOTES[code]
    except Exception:
        return None


@router.get("/{tid}/render")
def render_document(tid: str, rel: str | None = None):
    work = _load(tid)
    p = _resolve_work_rel(work, rel) if rel is not None else _resolve_doc_path(work)
    if not p:
        raise HTTPException(400, "등록된 문서가 없습니다 — 먼저 .dsd 를 올리세요.")
    if p.suffix.lower() not in ('.dsd', '.ksd'):
        raise HTTPException(400, "DSD·KSD 문서만 미리볼 수 있습니다.")
    if p.suffix.lower() == ".ksd":
        code = p.stem.split("_")[0]
        from core.forms import store as _fs
        xfm = _fs.load_xfm(code)
        if xfm:
            try:
                from core.codec import ksd_codec as _kc
                res = renderer.render(xfm)
                facts = _kc.extract_facts(_kc.read_contents(p.read_bytes()))
                filled = sum(1 for f in facts if (f.get("value") or "").strip())
                name = (_fs.krx_index().get(code) or {}).get("name") or code
                head = (f'<div class="dsd-p" style="margin:0 0 12px;color:#6b7684">'
                        f'거래소 서식 {code} · {name} · 입력칸 {len(facts)}개'
                        f'{f" · 채워진 값 {filled}개(엑셀 서식에서 확인)" if filled else ""}</div>')
                return {"ok": True, "document": p.name, "doc_name": res.doc_name or name,
                        "html": head + res.html, "toc": res.toc, "cell_count": 0}
            except Exception:
                pass
        n = _ksd_fields(p)
        return {"ok": True, "document": p.name, "doc_name": p.stem,
                "html": ('<div class="dart-page" style="padding:18px;font-size:13.5px">'
                         f'거래소 서식 {p.stem} · 입력칸 {n}개'
                         '<div style="color:#6b7684;margin-top:6px">'
                         f'서식 {p.stem.split("_")[0]} 을 보유하고 있지 않아 문서 모양을 표시할 수 '
                         '없습니다. 환경설정에서 거래소 서식을 받으세요. 값은 KINDart 엑셀 서식에서 봅니다.'
                         '</div></div>'),
                "toc": [], "cell_count": 0}
    data = p.read_bytes()
    try:
        doc = dsd_loader.load_bytes(data, name=p.name)

        def resolve_image(name: str) -> str:
            got = doc.read_image(name)
            if not got:
                return ""
            img, ctype = got
            return f"data:{ctype};base64,{base64.b64encode(img).decode()}"

        res = renderer.render(doc.xml_text, resolve_image=resolve_image, slots=rel is None,
                              form_notes=_form_notes_for(doc.xml_text))
    except Exception as e:
        raise HTTPException(400, f"렌더 실패: {e}")
    has_before = rel is None and before_document(work) is not None
    return {"ok": True, "document": Path(p).name, "doc_name": res.doc_name,
            "html": res.html, "toc": res.toc, "cell_count": len(res.cells),
            "placeholders": res.placeholders, "has_before": has_before,
            "base_sha": _doc_sha_v(p)}


@router.get("/{tid}/diff")
def document_diff(tid: str):
    work = _load(tid)
    p = _resolve_doc_path(work)
    if not p or p.suffix.lower() != ".dsd":
        raise HTTPException(400, "비교할 DSD 문서가 없습니다.")
    before = before_document(work)
    if not before:
        raise HTTPException(404, "작업 전 사본이 없습니다. 다음 실행부터 비교할 수 있습니다.")
    from core.viewer import doc_diff
    try:
        a = dsd_loader.load_bytes(before.read_bytes(), name=before.name).xml_text
        b = dsd_loader.load_bytes(p.read_bytes(), name=p.name).xml_text
        res = doc_diff.compare(a, b)
    except Exception as e:
        raise HTTPException(400, f"비교 실패. {e}. 다시 시도하세요.")
    res["before"] = before.name
    res["document"] = p.name
    return res


@router.get("/{tid}/diff/bases")
def document_diff_bases(tid: str):
    work = _load(tid)
    cur = before_document(work)
    base = Path(work.get("dir") or "")
    cur_rel = cur.relative_to(base).as_posix() if cur and base and str(cur).startswith(str(base)) else ""
    return {"ok": True, "bases": diff_bases(work), "current": cur_rel, "chosen": work.get("diff_base") or ""}


@router.post("/{tid}/diff/base")
def document_diff_set_base(tid: str, payload: dict = Body(default={})):
    work = _load(tid)
    rel = str((payload or {}).get("rel") or "").strip()
    if rel and rel not in {b["rel"] for b in diff_bases(work)}:
        raise HTTPException(400, "기준으로 고를 수 없는 파일입니다.")
    if rel:
        work["diff_base"] = rel
    else:
        work.pop("diff_base", None)
    _save(work)
    return {"ok": True, "chosen": rel}
