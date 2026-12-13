from __future__ import annotations

import io
import json
import threading
import time

from fastapi import APIRouter, Body, HTTPException, Request
from fastapi.responses import Response

from core.dart import catalog as _catalog
from core.forms import store

router = APIRouter(prefix="/api/forms", tags=["forms"])

_BULK: dict = {"running": False, "done": 0, "total": 0, "ok": 0,
               "fail": 0, "current": "", "finished_at": ""}


@router.get("")
def list_forms(kind: str = "dart", q: str = "", limit: int = 300):
    if kind == "krx":
        want = (q or "").strip()
        items = [{"code": c, "name": m.get("name") or "", "category": "거래소",
                  "version": m.get("version") or "", "held": True}
                 for c, m in store.krx_index().items()
                 if not want or want in (m.get("name") or "") or want in c]
        items.sort(key=lambda x: (x["name"] or "", x["code"]))
        return {"ok": True, "items": items[:limit], "total": len(items),
                "held_count": len(items)}
    if not _catalog.is_available():
        return {"ok": True, "items": [], "held_count": len(store.held(kind)),
                "note": "서식 카탈로그가 없습니다. 환경설정 공시 자료에서 'DART 서식 카탈로그'를 받으세요."}
    import json
    from pathlib import Path as _P
    tree_p = _catalog.catalog_dir() / "catalog.json"
    try:
        tree = json.loads(_P(tree_p).read_text(encoding="utf-8"))
    except Exception:
        tree = []
    want = (q or "").strip()
    items: list = []
    seen: dict = {}
    for main in tree:
        for biz in main.get("businesses", []):
            for rpt in biz.get("reports", []):
                name = rpt.get("name") or ""
                code = str(rpt.get("code") or "")
                if want and want not in name and want not in code:
                    continue
                cur = seen.get(code)
                if cur:
                    cat = main.get("name", "")
                    if cat and cat not in cur["category"]:
                        cur["category"] += ", " + cat
                    continue
                seen[code] = {"code": code, "name": name,
                              "category": main.get("name", ""),
                              "held": store.have(kind, code)}
                items.append(seen[code])
    items.sort(key=lambda x: (not x["held"], x["category"], x["name"]))
    return {"ok": True, "items": items[:limit], "total": len(items),
            "held_count": len(store.held(kind))}


@router.post("/{code}/fetch")
def fetch_one(code: str, payload: dict = Body(default={})):
    kind = str((payload or {}).get("kind") or "dart")
    if kind == "krx":
        raise HTTPException(400, store.KRX_RECEIVE_NOTE)
    r = store.fetch_dart(code)
    if not r.get("ok"):
        raise HTTPException(400, r.get("reason") or "서식을 받지 못했습니다.")
    return r


def _bulk_worker(codes: list[str]):
    _BULK.update(running=True, done=0, total=len(codes), ok=0, fail=0,
                 current="", finished_at="")
    for c in codes:
        _BULK["current"] = c
        try:
            r = store.fetch_dart(c)
            _BULK["ok" if r.get("ok") else "fail"] += 1
        except Exception:
            _BULK["fail"] += 1
        _BULK["done"] += 1
    _BULK.update(running=False, current="",
                 finished_at=time.strftime("%Y-%m-%dT%H:%M:%S"))


@router.post("/fetch-all")
def fetch_all(payload: dict = Body(default={})):
    if _BULK["running"]:
        raise HTTPException(409, "이미 일괄 취득이 진행 중입니다.")
    if not _catalog.is_available():
        raise HTTPException(400, "서식 카탈로그가 먼저 필요합니다. 환경설정 공시 자료에서 받으세요.")
    only_missing = bool((payload or {}).get("only_missing", True))
    data = list_forms(kind="dart", limit=10000)
    codes = [i["code"] for i in data["items"]
             if i["code"] and (not only_missing or not i["held"])]
    if not codes:
        return {"ok": True, "started": False, "note": "받을 서식이 없습니다(이미 보유)."}
    threading.Thread(target=_bulk_worker, args=(codes,), daemon=True).start()
    return {"ok": True, "started": True, "total": len(codes)}


@router.get("/progress")
def bulk_progress():
    return {"ok": True, **_BULK}


KRX_ORIGINS = {"http://filing.krx.co.kr", "https://filing.krx.co.kr",
               "http://kind.krx.co.kr", "https://kind.krx.co.kr"}
MAX_FORM_BYTES = 8 * 1024 * 1024


def _cors(origin: str) -> dict:
    if origin in KRX_ORIGINS:
        return {"Access-Control-Allow-Origin": origin,
                "Access-Control-Allow-Headers": "content-type",
                "Access-Control-Allow-Methods": "POST, OPTIONS",
                "Access-Control-Allow-Private-Network": "true"}
    return {}


@router.options("/krx/receive")
def krx_receive_preflight(request: Request):
    return Response(status_code=204, headers=_cors(request.headers.get("origin", "")))


@router.post("/krx/receive")
async def krx_receive(request: Request):
    origin = request.headers.get("origin", "")
    hdrs = _cors(origin)
    if origin and not hdrs:
        raise HTTPException(403, "허용되지 않은 출처입니다 — KIND 페이지에서 실행하세요.")
    q = request.query_params
    blob = await request.body()
    if len(blob) > MAX_FORM_BYTES:
        raise HTTPException(413, "서식 파일이 너무 큽니다.")
    r = store.receive_krx(q.get("code", ""), q.get("ver", ""), q.get("name", ""), blob)
    if r.get("ok"):
        _schedule_reindex()
    return Response(json.dumps(r, ensure_ascii=False),
                    status_code=200 if r.get("ok") else 400,
                    media_type="application/json", headers=hdrs)


_REINDEX_TIMER: list = [None]


def _schedule_reindex(delay: float = 20.0) -> None:
    import threading

    def _go():
        _REINDEX_TIMER[0] = None
        try:
            from core.knowledge import store as ks
            ks.rebuild()
        except Exception:
            pass
    t = _REINDEX_TIMER[0]
    if t is not None:
        t.cancel()
    _REINDEX_TIMER[0] = threading.Timer(delay, _go)
    _REINDEX_TIMER[0].daemon = True
    _REINDEX_TIMER[0].start()


def _codes_without_memo() -> list[str]:
    d = store.forms_dir() / "krx"
    if not d.is_dir():
        return []
    out = []
    for sub in sorted(x for x in d.iterdir() if x.is_dir()):
        if sub.name in ("lib", "attach"):
            continue
        if any(sub.glob("*.xfm")) and not any(sub.glob("*.txt")):
            out.append(sub.name)
    return out


KRX_RANGES = [(11200, 11400, "주요사항보고서 계열"),
              (70000, 72499, "주요경영사항"),
              (90000, 92499, "첨부·특수서식(미확인)")]


KRX_NEAR = 20
KRX_STEP = 50


def _sweep_targets(ranges: list, held_codes, every: bool, refresh: bool) -> tuple[list[str], int, bool]:
    def inside(n: int) -> bool:
        return any(a <= n <= b for a, b in ranges)
    held = sorted({int(c) for c in held_codes if str(c).isdigit() and inside(int(c))})
    adaptive = bool(held) and not every
    if adaptive:
        pick: set[int] = set()
        for h in held:
            pick.update(n for n in range(h - KRX_NEAR, h + KRX_NEAR + 1) if inside(n))
        for a, b in ranges:
            pick.update(range(a, b + 1, KRX_STEP))
        nums = sorted(pick)
    else:
        nums = [n for a, b in ranges for n in range(a, b + 1)]
    have = set(held)
    nums = ([n for n in nums if n in have] if refresh else []) + [n for n in nums if n not in have]
    return [str(n) for n in nums], len(held), adaptive


KRX_SWEEP_NOTE = ("거래소에는 서식 목록 API 가 없어, 서식을 탐색을 통해 저장합니다. "
                  "서버에 주기적으로 업데이트하고 있으나 직접 업데이트할 경우 아래 스크립트를 실행합니다. "
                  "실행하는 동안 거래소 로그인을 유지하세요.")

KRX_VERSIONS_WIDE = [f"5.{n:02d}" for n in range(20, 0, -1)] + ["5.1"]


@router.get("/krx/snippet")
def krx_snippet(request: Request, codes: str = "", ver: str = "",
                start: str = "", end: str = "", conc: int = 6, refresh: int = 0):
    host = request.headers.get("host") or request.url.netloc or ""
    port = host.rsplit(":", 1)[1] if ":" in host else str(request.url.port or "")
    base = "http://127.0.0.1" + (f":{port}" if port else "")
    lst = [c.strip() for c in (codes or "").split(",") if c.strip()]
    def _num(v):
        v = str(v or "").strip()
        return int(v) if v.isdigit() else 0
    s_, e_ = _num(start), _num(end)
    if bool(str(start or "").strip()) != bool(str(end or "").strip()) or (s_ and e_ and s_ > e_):
        raise HTTPException(400, "번호 범위는 시작과 끝을 함께 넣으세요. 둘 다 비우면 전체입니다.")
    ranges = ([[s_, e_]] if s_ and e_
              else [[a, b] for a, b, _ in KRX_RANGES])
    held_ver = {c: str((m or {}).get("version") or "") for c, m in (store.krx_index() or {}).items()}
    sweep, held_in, adaptive = _sweep_targets(ranges, held_ver, every=bool(s_ and e_), refresh=bool(refresh))
    vers = [v.strip() for v in (ver or "").split(",") if v.strip()] or \
        ["5.02", "5.03", "5.01", "5.04", "5.05", "5.06", "5.07", "5.08", "2"]
    lines = [
        "(async () => {",
        f'  const RELAY = "{base}/api/forms/krx/receive";',
        f"  const VERS = {json.dumps(vers)};",
        f"  const CODES = {json.dumps(lst)};        // 비어 있으면 구간 스윕",
        f"  const HAVE = new Set({json.dumps(sorted(store.krx_index().keys()))});",
        "  // 서식은 있는데 기재요령(.txt)이 없는 코드. 이것만 따로 마저 받는다 —",
        "  // 보유분을 통째로 건너뛰면 기재요령은 영영 안 들어온다.",
        f"  const NEEDMEMO = {json.dumps(_codes_without_memo())};",
        f"  const RANGES = {json.dumps(ranges)}, CONC = {int(conc)};",
        "  // 훑을 번호. ADAPT 면 가진 번호의 앞뒤와 빈 구간의 표본만 담겨 있고, 새 서식이 나오면 그 앞뒤를 더 넣는다.",
        f"  const SWEEP = {json.dumps([] if lst else sweep)};",
        f"  const ADAPT = {'true' if adaptive and not lst else 'false'}, NEAR = {KRX_NEAR};",
        "  // 가진 서식도 다시 받는가(개정 확인). 가진 서식은 바로 위 두 판 → 가진 판 순으로 묻는다 —",
        "  // 개정되면 판 번호가 0.01 씩 오른다. 셋 다 답이 없을 때만 나머지 판을 훑는다(요청 수를 줄인다).",
        f"  const REFRESH = {'true' if refresh else 'false'};",
        f"  const HELDVER = {json.dumps(held_ver if refresh else {})};",
        f"  const WIDE = {json.dumps(KRX_VERSIONS_WIDE)};",
        "  const num = (v) => String(v).split(/[._]/).map(Number);",
        "  const above = (a, b) => { const x = num(a), y = num(b);",
        "    for (let i = 0; i < Math.max(x.length, y.length); i++) {",
        "      if ((x[i] || 0) !== (y[i] || 0)) return (x[i] || 0) > (y[i] || 0); } return false; };",
        "  const versOf = (code) => {",
        "    const hv = HELDVER[code];",
        "    if (!REFRESH || !hv) return VERS;",
        "    const m = /^(\\d+)\\.(\\d{2})$/.exec(hv);",
        "    const next = m ? [2, 1].map(k => m[1] + \".\" + String(Number(m[2]) + k).padStart(2, \"0\")) : [];",
        "    const rest = WIDE.filter(v => above(v, hv) && !next.includes(v)).concat(VERS.filter(v => v !== hv));",
        "    return next.concat([hv], rest);",
        "  };",
        "",
        "  // editor.do 는 작성 중 문서(applNo) 컨텍스트를 요구한다. 페이지에서 찾는다.",
        "  const pick = (n) => {",
        '    const el = document.querySelector(`[name="${n}"],#${n}`);',
        "    if (el && el.value) return el.value;",
        "    const m = document.documentElement.innerHTML.match(",
        '      new RegExp(n + \'["\\\'\\\\s:=]+([0-9A-Za-z]{4,})\'));',
        "    return m ? m[1] : \"\";",
        "  };",
        '  const isurCd = pick("isurCd"), applNo = pick("applNo");',
        "  if (!applNo) { console.error(",
        '    "applNo 를 찾지 못했습니다 — KIND 에서 아무 서식이나 \'작성\' 으로 들어가",',
        '    "임시저장된 문서 화면을 연 뒤 그 탭에서 다시 실행하세요."); return; }',
        '  console.log("컨텍스트", { isurCd, applNo });',
        "",
        "  // editorDiv 10=서식(.xfm), 11=기재요령(.txt). 기재요령이 있어야 지식",
        "  // 베이스에 '거래소' 조각이 생긴다 — 10 만 받으면 색인이 0 으로 남는다.",
        "  let lastHead = \"\";   // 서식이 아닌 응답의 앞부분 — 왜 못 받았는지 보이려고 남긴다",
        "  const editor = async (formCd, formVer, div) => {",
        "    const q = new URLSearchParams({ method: \"searchDisclosureEditor\",",
        '      submitDiv: "1", formCd, formVer, editorDiv: div || "10",',
        '      wrtrptMaindocTpCd: "1", disclsAcptTpCd: "F", isurCd, applNo });',
        '    const r = await fetch("/submission/editor.do?" + q, { method: "POST",',
        '      credentials: "include",',
        '      headers: { "Content-Type": "application/x-www-form-urlencoded" }, body: "" });',
        "    const t = await r.text();",
        "    // 없는 코드는 로그인 HTML 이나 빈 응답이 온다 — 서식인지 형태로 가른다",
        '    const ok = t.trimStart().startsWith("<?xml") &&',
        '      (t.includes("anyxform") || t.includes("AnyXForm") || t.includes("<xf:"));',
        "    if (!ok) lastHead = t.slice(0, 160).replace(/\\s+/g, \" \");",
        "    return ok ? t : null;",
        "  };",
        "",
        "  let found = 0, done = 0, memos = 0, revised = 0, same = 0;",
        "  let list = [];",
        "  const queued = new Set();",
        "  const inRange = (n) => RANGES.some(([a, b]) => n >= a && n <= b);",
        "  // 새 서식이 나온 번호의 앞뒤를 대상에 더한다(서식은 번호가 몰려 있다)",
        "  const widen = (code) => {",
        "    if (!ADAPT) return;",
        "    const n = Number(code);",
        "    for (let k = n - NEAR; k <= n + NEAR; k++) {",
        "      const c = String(k);",
        "      if (inRange(k) && !queued.has(c) && !HAVE.has(c)) { queued.add(c); list.push(c); }",
        "    }",
        "  };",
        "  const send = async (code, v, ext, body) => {",
        '    const res = await fetch(RELAY + "?" + new URLSearchParams(',
        '      { code, ver: v, name: code + "(" + v + ")." + ext }),',
        '      { method: "POST", body });',
        "    if (!res.ok) return \"\";",
        "    try { return (await res.json()).state || \"new\"; } catch (e) { return \"new\"; }",
        "  };",
        "  const probe = async (code) => {",
        "    for (const v of versOf(code)) {",
        '      const t = await editor(code, v, "10");',
        "      if (!t) continue;",
        '      const name = (t.match(/title_ko="([^"]*)"/) || [])[1] || "";',
        '      const st = await send(code, v, "xfm", t);',
        '      if (st === "same") same++;',
        '      else if (st === "revised") { revised++; console.log("개정", code, v, name); }',
        '      else if (st) { found++; console.log(code, v, name); widen(code); }',
        '      else console.warn(code, "저장 실패");',
        "      // 기재요령은 없는 서식도 있다 — 없으면 조용히 건너뛴다. 서식이 그대로면 다시 받지 않는다.",
        '      if (st === "same") return true;',
        "      try {",
        '        const memo = await editor(code, v, "11");',
        '        if (memo && memo.includes("memolist") && await send(code, v, "txt", memo) !== "")',
        "          memos++;",
        "      } catch (e) {}",
        "      return true;",
        "    }",
        "    return false;",
        "  };",
        "",
        "  const memoOnly = async (code) => {",
        "    for (const v of VERS) {",
        '      const memo = await editor(code, v, "11");',
        '      if (memo && memo.includes("memolist")) {',
        '        if (await send(code, v, "txt", memo)) memos++;',
        "        return;",
        "      }",
        "    }",
        "  };",
        "  // 4천 건을 돌리기 전에 먼저 본다 — 거래소에 있는 게 확실한 서식 하나도 못 받으면",
        "  // 로그인이 풀렸거나 applNo 가 맞지 않은 것이다. 그대로 돌리면 헛돌고(서식 1개당",
        "  // 요청 9번) 이유도 모른 채 '저장 0' 으로 끝난다.",
        "  if (!CODES.length) {",
        "    const canary = [...HAVE].slice(0, 2).concat([\"72023\", \"70657\"]);",
        "    let alive = false;",
        "    for (const c of canary) {",
        "      for (const v of VERS) { if (await editor(c, v, \"10\")) { alive = true; break; } }",
        "      if (alive) break;",
        "    }",
        "    if (!alive) { console.error(",
        '      "거래소가 서식을 돌려주지 않아 멈췄습니다. 로그인이 풀렸는지(오른쪽 위 접속종료예정시간),",',
        '      "서식을 \'작성\' 으로 연 화면에서 실행했는지 확인하세요.",',
        '      { isurCd, applNo, 첫응답: lastHead }); return; }',
        "  }",
        "  // 이미 가진 서식은 목록에 없다(거래소에 보내는 요청을 줄인다). 다시 받기를 켜면 가진 것이 맨 앞에 있다",
        "  list = CODES.length ? CODES : SWEEP.slice();",
        "  list.forEach(c => queued.add(c));",
        '  console.log(`대상 ${list.length}개` + (REFRESH ? ` (보유 ${HAVE.size}개 포함)` : ` (보유 ${HAVE.size}개 제외)`)',
        '    + (ADAPT ? " · 가진 번호 앞뒤와 표본부터 탐색" : ""));',
        "  let i = 0;",
        "  const worker = async () => { while (i < list.length) {",
        "    const c = list[i++]; await probe(c);",
        "    if (++done % 100 === 0) console.log(`진행 ${done}/${list.length} · 신규 ${found} · 개정 ${revised}`);",
        "  } };",
        "  await Promise.all(Array.from({ length: CONC }, worker));",
        "  if (NEEDMEMO.length) {",
        '    console.log(`기재요령 마저 받기 ${NEEDMEMO.length}개`);',
        "    let j = 0;",
        "    const mw = async () => { while (j < NEEDMEMO.length) await memoOnly(NEEDMEMO[j++]); };",
        "    await Promise.all(Array.from({ length: CONC }, mw));",
        "  }",
        "  console.log(`끝: ${list.length}개 시도, 신규 ${found}개, 개정 ${revised}개, 그대로 ${same}개, 기재요령 ${memos}개`);",
        "  if (!found && lastHead) console.warn(\"마지막으로 받은 응답:\", lastHead);",
        "})();",
    ]
    span = " · ".join(f"{a}~{b}" for a, b in ranges)
    if lst:
        note = store.KRX_RECEIVE_NOTE
    else:
        total = len(sweep)
        requests = (total - (held_in if refresh else 0)) * len(vers) + (held_in * 3 if refresh else 0) \
            + len(_codes_without_memo()) * len(vers)
        note = KRX_SWEEP_NOTE
    return {"ok": True, "snippet": "\n".join(lines), "note": note,
            "mode": "codes" if lst else "sweep", "span": span, "all_ranges": not (s_ and e_),
            "requests": 0 if lst else requests, "adaptive": bool(adaptive and not lst),
            "refresh": bool(refresh),
            "ranges": [{"start": a, "end": b, "label": ko} for a, b, ko in KRX_RANGES]}


@router.post("/krx/import")
def krx_import(payload: dict = Body(...)):
    src = str((payload or {}).get("path") or "").strip()
    if not src:
        raise HTTPException(400, "가져올 폴더 경로(path)가 필요합니다.")
    r = store.import_krx_dir(src, overwrite=bool((payload or {}).get("overwrite")))
    if not r.get("ok"):
        raise HTTPException(400, r.get("reason") or "가져오지 못했습니다.")
    return r


@router.get("/resolve")
def resolve_form(name: str = "", authority: str = ""):
    a = (authority or "").upper()
    if a == "KRX":
        return {"ok": True, "authority": "KRX",
                "candidates": [{**c, "held": True} for c in store.find_krx_by_name(name)]}
    if a == "DART":
        return {"ok": True, "authority": "DART",
                "candidates": store.find_dart_by_name(name)}
    return {"ok": True, "authority": a, "candidates": []}


DL_KINDS = ("dart", "krx")
DL_FMTS = ("excel", "doc")


def _attach(name: str) -> dict:
    import urllib.parse
    return {"Content-Disposition":
            "attachment; filename*=UTF-8''" + urllib.parse.quote(name)}


def _dart_dsd_bytes(code: str) -> tuple[bytes, str]:
    import zipfile
    from core.codec import dsd_meta
    got = store.load_dst(code)
    if not got:
        r = store.fetch_dart(code)
        if not r.get("ok"):
            raise HTTPException(400, r.get("reason") or "서식을 받지 못했습니다.")
        got = store.load_dst(code)
        if not got:
            raise HTTPException(400, f"서식 {code} 본체(.dst)를 찾지 못했습니다.")
    raw, ver = got
    contents = dsd_meta.normalize_from_opendart(raw)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("contents.xml", contents)
        z.writestr("meta.xml", dsd_meta.build_meta_xml(contents.decode("utf-8", "replace")))
    out = buf.getvalue()
    problems = dsd_meta.check_openable(out)
    if problems:
        raise HTTPException(500, "빈 서식이 편집기에서 열리지 않는 형태입니다: "
                            + "; ".join(problems[:2]))
    return out, ver


@router.get("/{code}/download")
def download_form(code: str, kind: str = "dart", fmt: str = "excel"):
    kind, fmt = str(kind).lower(), str(fmt).lower()
    if kind not in DL_KINDS or fmt not in DL_FMTS:
        raise HTTPException(400, f"kind 는 {DL_KINDS}, fmt 는 {DL_FMTS} 중 하나여야 합니다.")
    xlsx = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"

    if kind == "dart":
        dsd, ver = _dart_dsd_bytes(code)
        if fmt == "doc":
            return Response(dsd, media_type="application/octet-stream",
                            headers=_attach(f"{code}_서식_{ver or 'x'}.dsd"))
        from core.codec import dsd_codec
        try:
            out = dsd_codec.make_form_workbook(
                dsd, f"{code}.dsd", attachments=_catalog.appendix_of(code) or None)
            wb = out[0] if isinstance(out, tuple) else out
        except Exception as e:
            raise HTTPException(400, f"입력 엑셀 생성 실패: {e}")
        buf = io.BytesIO(); wb.save(buf)
        return Response(buf.getvalue(), media_type=xlsx,
                        headers=_attach(f"{code}_입력.xlsx"))

    if not store.load_xfm(code):
        raise HTTPException(400, f"거래소 서식 {code} 를 보유하고 있지 않습니다 — "
                                 "'서식 라이브러리'에서 먼저 받으세요.")
    from server.api import krx as _krx
    return _krx.form_excel(code) if fmt == "excel" else _krx.new_ksd({"code": code})

@router.get("/{code}/tree")
def form_tree(code: str, kind: str = "dart"):
    if kind != "dart":
        return {"ok": True, "code": code, "kind": kind, "attachments": [], "units": [],
                "note": "거래소 서식의 첨부·단위 구성은 아직 읽지 않습니다(미구현)."}
    out = []
    for a in _catalog.appendix_of(code):
        c = str(a.get("code") or "")
        cat_name = (a.get("name") or "")
        if cat_name.startswith("서식 "):
            cat_name = ""
        name = cat_name or store.dart_doc_name(c)
        out.append({"code": c, "type": a.get("type", ""),
                    "held": store.have("dart", c),
                    "known": bool(name),
                    "name": name or f"서식 {c}"})
    return {"ok": True, "code": code, "kind": "dart", "attachments": out,
            "units": store.dart_units(code),
            "held": store.have("dart", code)}


@router.get("/{code}/preview")
def preview_form(code: str, kind: str = "dart"):
    from core.viewer import renderer
    kind = str(kind).lower()
    if kind == "krx":
        xfm = store.load_xfm(code)
        if not xfm:
            raise HTTPException(400, f"거래소 서식 {code} 를 보유하고 있지 않습니다 — "
                                     "'서식 라이브러리'에서 먼저 받으세요.")
        name = (store.krx_index().get(code) or {}).get("name") or code
        src = xfm
    else:
        dsd, _ = _dart_dsd_bytes(code)
        from core.viewer import dsd_loader
        doc = dsd_loader.load_bytes(dsd, name=f"{code}.dsd")
        name = store.dart_doc_name(code) or code
        src = doc.xml_text
    try:
        res = renderer.render(src)
    except Exception as e:
        raise HTTPException(400, f"미리보기 생성 실패: {e}")
    return {"ok": True, "code": code, "kind": kind, "name": name,
            "html": res.html, "toc": res.toc, "cell_count": len(res.cells)}


@router.post("/guide/reindex")
def guide_reindex():
    from core.knowledge import store as ks
    return ks.rebuild()


@router.get("/guide/stats")
def guide_stats():
    from core.knowledge import store as ks
    return {"ok": True, **ks.stats()}


@router.get("/guide/search")
def guide_search(q: str = "", code: str = "", limit: int = 5):
    from core.knowledge import store as ks
    return {"ok": True, "query": q, "hits": ks.search(q, limit=limit, code=code)}


@router.post("/taxonomy")
async def import_taxonomy(request: Request):
    from core.forms import taxonomy as tx
    form = await request.form()
    f = form.get("file")
    if not f or not getattr(f, "filename", ""):
        raise HTTPException(400, "서식 목록 파일이 필요합니다.")
    raw = await f.read()
    if len(raw) > MAX_FORM_BYTES:
        raise HTTPException(413, "파일이 너무 큽니다.")
    items = tx.parse(raw)
    if not items:
        raise HTTPException(400, "서식 목록을 읽지 못했습니다 — 거래소 제출시스템 "
                                 "'새로 만들기' 화면의 EXCEL 버튼으로 받은 파일인지 확인하세요.")
    day = tx.excel_created(raw)
    if not day:
        try:
            ms = float(form.get("modified") or 0)
            day = time.strftime("%Y-%m-%d", time.localtime(ms / 1000)) if ms > 0 else ""
        except (TypeError, ValueError):
            day = ""
    return tx.save(items, excel_date=day)


@router.get("/taxonomy")
def get_taxonomy():
    from core.forms import taxonomy as tx
    items = tx.load()
    return {"ok": True, "count": len(items), "source": tx.source(), "dated": tx.dated(),
            "linked": sum(1 for i in items if i.get("code")),
            "tree": tx.tree()}


@router.get("/guide/refs")
def list_refs():
    from core.knowledge import refs
    try:
        items = refs.list_dart()
        err = ""
    except Exception as e:
        items, err = [], f"자료실 조회 실패: {type(e).__name__}"
    return {"ok": True, "items": items, "held": refs.held(),
            "dir": str(refs.guide_dir()), "krx_note": refs.KRX_NOTE, "error": err}


@router.post("/guide/refs/fetch")
def fetch_ref(payload: dict = Body(...)):
    from core.knowledge import refs
    fid = str((payload or {}).get("id") or "").strip()
    sn = str((payload or {}).get("sn") or "").strip()
    if not fid:
        raise HTTPException(400, "첨부 식별자(id)가 필요합니다.")
    try:
        return refs.fetch_file(fid, sn, str((payload or {}).get("name") or ""))
    except Exception as e:
        raise HTTPException(400, f"내려받지 못했습니다: {type(e).__name__}")


@router.get("/guide/rules")
def list_rules():
    from core.knowledge import refs
    try:
        items, _op, _csrf = refs.list_krx_rules()
        return {"ok": True, "items": items}
    except Exception as e:
        return {"ok": True, "items": [], "error": f"규정 목록 조회 실패: {type(e).__name__}"}


@router.post("/guide/rules/fetch")
def fetch_rules(payload: dict = Body(default={})):
    from core.knowledge import refs
    items, op, csrf = refs.list_krx_rules()
    want = str((payload or {}).get("bookid") or "").strip()
    if want:
        items = [i for i in items if i["bookid"] == want]
        if not items:
            raise HTTPException(404, "그런 규정이 목록에 없습니다.")
    done, failed = [], []
    for it in items:
        try:
            r = refs.fetch_krx_rule(it["bookid"], it["noform"], it["title"], op, csrf)
            (done if r.get("ok") else failed).append(it["title"])
        except Exception:
            failed.append(it["title"])
    return {"ok": True, "fetched": len(done), "failed": failed,
            "titles": done[:20]}


@router.get("/browse")
def browse_forms():
    from core.forms import taxonomy as tx
    from server.api.search import event_by_code
    ev = event_by_code()
    groups = []

    krx_tree = tx.tree()
    if krx_tree:
        cats = []
        for c in krx_tree:
            biz = [{"name": b["name"],
                    "forms": [{"code": f.get("code") or "", "name": f["name"],
                               "kind": "krx", "held": bool(f.get("code")),
                               "dest": f.get("dest") or "",
                               "event": ev.get(f.get("code") or "")}
                              for f in b["forms"]]}
                   for b in c["businesses"]]
            cats.append({"name": c["name"], "businesses": biz,
                         "count": sum(len(b["forms"]) for b in biz)})
        groups.append({"kind": "krx", "name": "거래소 서식", "categories": cats,
                       "count": sum(c["count"] for c in cats)})

    if _catalog.is_available():
        try:
            tree = json.loads((_catalog.catalog_dir() / "catalog.json")
                              .read_text(encoding="utf-8"))
        except Exception:
            tree = []
        cats = []
        for main in tree:
            biz = []
            for b in main.get("businesses", []):
                forms = [{"code": str(r.get("code") or ""), "name": r.get("name") or "",
                          "kind": "dart", "held": store.have("dart", str(r.get("code") or "")),
                          "dest": "금감원",
                          "event": ev.get(str(r.get("code") or ""))}
                         for r in b.get("reports", []) if r.get("code")]
                if forms:
                    biz.append({"name": b.get("name") or "(업무 없음)", "forms": forms})
            if biz:
                cats.append({"name": main.get("name") or "(분류 없음)", "businesses": biz,
                             "count": sum(len(x["forms"]) for x in biz)})
        if cats:
            groups.append({"kind": "dart", "name": "DART 서식", "categories": cats,
                           "count": sum(c["count"] for c in cats)})

    note = ""
    if not groups:
        note = ("분류가 아직 없습니다. 환경설정 공시 자료에서 'DART 서식 카탈로그'와 "
                "'표준 서식 동기화'(거래소)를 먼저 실행하세요.")

    merged: dict = {}
    for g in groups:
        for cat in g["categories"]:
            m = merged.setdefault(cat["name"], {"name": cat["name"], "businesses": {},
                                                "count": 0, "orgs": []})
            if g["kind"] not in m["orgs"]:
                m["orgs"].append(g["kind"])
            for b in cat["businesses"]:
                bb = m["businesses"].setdefault(b["name"], {"name": b["name"], "forms": []})
                bb["forms"].extend(b["forms"])
            m["count"] += cat["count"]
    tabs = [{"name": m["name"], "count": m["count"], "orgs": m["orgs"],
             "businesses": sorted(m["businesses"].values(),
                                  key=lambda x: (-len(x["forms"]), x["name"]))}
            for m in sorted(merged.values(), key=lambda x: -x["count"])]
    return {"ok": True, "groups": groups, "tabs": tabs, "note": note}


@router.post("/guide/sync")
def sync_guide():
    from core.knowledge import refs, store as ks
    out = {"dart": {}, "krx_materials": {}, "krx_rules": {}, "index": {}}
    try:
        out["dart"] = refs.sync_dart()
    except Exception as e:
        out["dart"] = {"error": f"{type(e).__name__}"}
    try:
        out["krx_materials"] = refs.sync_krx_materials()
    except Exception as e:
        out["krx_materials"] = {"error": f"{type(e).__name__}"}
    try:
        items, op, csrf = refs.list_krx_rules()
        done, failed = [], []
        for it in items:
            try:
                r = refs.fetch_krx_rule(it["bookid"], it["noform"], it["title"], op, csrf)
                (done if r.get("ok") else failed).append(it["title"])
            except Exception:
                failed.append(it["title"])
        out["krx_rules"] = {"fetched": len(done), "failed": failed}
    except Exception as e:
        out["krx_rules"] = {"error": f"{type(e).__name__}"}
    out["index"] = ks.rebuild()
    return {"ok": True, **out}


DEADLINE_WORDS = ("신고하여야", "제출하여야", "당일", "익일", "이내에", "지체없이",
                  "지체 없이", "다음 날", "영업일", "기한", "때까지")


@router.get("/{code}/deadline")
def form_deadline(code: str, kind: str = ""):
    from core.knowledge import store as ks
    from server.api.search import event_by_code
    ev = (event_by_code() or {}).get(str(code).strip())
    if ev:
        return {"ok": True, "code": code, "mode": "계산", "event": ev, "hits": []}

    from core.knowledge import deadlines as dl
    table = dl.for_code(code)
    if table:
        return {"ok": True, "code": code, "mode": "찾기", "event": None,
                "hits": table, "source": "표"}

    name = ""
    try:
        from core.forms import store as fs
        name = (fs.krx_index().get(str(code)) or {}).get("name") or ""
        if not name:
            from core.dart import catalog as _c
            name = (_c.form_info(str(code)) or {}).get("name") or ""
    except Exception:
        pass
    hits = []
    seen = set()
    for q in ([name] if name else []) + [f"{name} 신고", f"{name} 제출기한"]:
        for h in ks.search(q, limit=6, code=str(code)) or ks.search(q, limit=6):
            text = h.get("text") or ""
            if not any(w in text for w in DEADLINE_WORDS):
                continue
            key = (h.get("source"), text[:40])
            if key in seen:
                continue
            seen.add(key)
            hits.append(h)
        if len(hits) >= 3:
            break
    return {"ok": True, "code": code, "mode": "찾기", "event": None,
            "hits": hits[:3], "name": name,
            "note": ("" if hits else
                     "보유 자료에서 이 서식의 기한 문구를 찾지 못했습니다 — "
                     "환경설정에서 규정·해설서를 받으면 찾을 수 있습니다.")}
