import argparse
import json
import os
import re
import shutil
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
KINDS = {
    "kifrs-8400": ("8400_kifrs.xlsx", "K-IFRS, 개별(별도) 재무제표"),
    "kifrs-7540": ("7540_kifrs.xlsx", "K-IFRS, 연결재무제표"),
    "kgaap-8400": ("8400_kgaap.xlsx", "일반기업회계기준, 개별 재무제표"),
    "kgaap-7540": ("7540_kgaap.xlsx", "일반기업회계기준, 연결재무제표"),
    "small-8400": ("8400_small.xlsx", "소규모기업용 감사조서서식(일반기업회계기준)"),
}


def _edition() -> dict:
    try:
        return json.loads((HERE / "forms" / "edition.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


EDITION = str(_edition().get("edition") or "")
ANSWERS = ("Y", "N", "N/A", "")
COL_ANSWER, COL_REMARK, COL_SERIAL = 6, 7, 9
TOC_APPLY, TOC_NOTE, TOC_SERIAL, TOC_FIRST_ROW = 7, 8, 10, 11


class Refuse(Exception):
    pass


def _flat(v) -> str:
    return re.sub(r"\s+", " ", str(v)).strip() if v not in (None, "") else ""


def _sheets(wb):
    main = next((s for s in wb.worksheets if s.title.strip() in ("8400", "7540")), None)
    toc = next((s for s in wb.worksheets if s.title.startswith("공시사항점검표 목차")), None)
    if main is None or toc is None:
        raise Refuse("공시사항점검표 파일이 아닙니다(본문 시트 8400·7540 또는 목차 시트가 없음)")
    return main, toc


def _is_header(ws, r: int) -> bool:
    return re.sub(r"\s", "", str(ws.cell(r, COL_ANSWER).value or "")) == "검토"


def _layout(ws) -> dict:
    for r in range(1, ws.max_row + 1):
        if _is_header(ws, r):
            if "K-IFRS" in str(ws.cell(r, 1).value or ""):
                return {"ref": 1, "content": (2, 3, 4, 5), "company": (7, 2), "period": (9, 2)}
            return {"ref": 5, "content": (1, 2, 3, 4), "company": (10, 2), "period": (12, 2)}
    raise Refuse("본문 시트에서 '검토' 머리 행을 찾지 못했습니다")


def _title_keys(toc_ws) -> set[str]:
    return {re.sub(r"\s", "", t["number"] + t["title"]) for t in parse_toc(toc_ws)}


def parse_items(ws, titles: set[str] = frozenset()) -> list[dict]:
    lay = _layout(ws)
    rows = [(r, ws.cell(r, COL_SERIAL).value) for r in range(1, ws.max_row + 1)]
    rows = [(r, s) for r, s in rows if isinstance(s, str) and re.match(r"^(DN|FN)", s)]
    out, seen, i = [], set(), 0
    while i < len(rows):
        j = i
        while j < len(rows) and rows[j][1] == rows[i][1] and rows[j][0] == rows[i][0] + (j - i):
            j += 1
        block, serial = [r for r, _ in rows[i:j]], rows[i][1]
        head = next((k for k, r in enumerate(block) if _is_header(ws, r)), None)
        skip = set(block[: head + 1]) if head is not None else ({block[0]} if serial not in seen else set())
        seen.add(serial)
        ref = ""
        for r in block:
            if r in skip:
                continue
            cells = [(c, _flat(ws.cell(r, c).value)) for c in lay["content"]]
            text = " ".join(t for _, t in cells if t)
            own = _flat(ws.cell(r, lay["ref"]).value)
            if (not text and not own) or re.sub(r"\s", "", text) in titles:
                continue
            ref = own or ref
            depth = next((k for k, (_, t) in enumerate(cells) if t), 0)
            out.append({"row": r, "serial": serial, "ref": ref, "depth": depth, "text": text,
                        "answer": _flat(ws.cell(r, COL_ANSWER).value), "remark": _flat(ws.cell(r, COL_REMARK).value)})
        i = j
    return out


def parse_toc(ws) -> list[dict]:
    out = []
    for r in range(TOC_FIRST_ROW, ws.max_row + 1):
        serial = ws.cell(r, TOC_SERIAL).value
        if not isinstance(serial, str) or not re.match(r"^(DN|FN)", serial):
            continue
        parts = [_flat(ws.cell(r, c).value) for c in range(1, 7)]
        first = next((k for k, t in enumerate(parts) if t), 0)
        out.append({"row": r, "serial": serial, "depth": first, "number": parts[first],
                    "title": " ".join(t for t in parts[first + 1:] if t),
                    "applicable": _flat(ws.cell(r, TOC_APPLY).value), "note": _flat(ws.cell(r, TOC_NOTE).value)})
    return out


def _load(path: str):
    import openpyxl
    p = Path(path)
    if not p.is_file():
        raise Refuse(f"파일이 없습니다: {path}")
    return openpyxl.load_workbook(p)


def cmd_list(_a) -> dict:
    return {"edition": EDITION, "kinds": [{"kind": k, "for": d, "file": f} for k, (f, d) in KINDS.items()]}


def cmd_new(a) -> dict:
    if a.kind not in KINDS:
        raise Refuse(f"종류는 {', '.join(KINDS)} 중 하나입니다")
    out = Path(a.out)
    if out.suffix.lower() != ".xlsx":
        raise Refuse("저장 이름은 .xlsx 로 끝나야 합니다")
    if out.exists() and not a.force:
        raise Refuse(f"이미 있습니다: {out} (다른 이름을 쓰거나 --force)")
    out.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(HERE / "forms" / KINDS[a.kind][0], out)
    wb = _load(str(out))
    main, toc = _sheets(wb)
    return {"file": str(out), "kind": a.kind, "for": KINDS[a.kind][1], "edition": EDITION,
            "sections": len(parse_toc(toc)), "items": len(parse_items(main, _title_keys(toc)))}


def cmd_toc(a) -> dict:
    main, toc = _sheets(_load(a.file))
    count: dict[str, int] = {}
    for it in parse_items(main, _title_keys(toc)):
        count[it["serial"]] = count.get(it["serial"], 0) + 1
    rows = parse_toc(toc)
    for t in rows:
        t["items"] = count.get(t["serial"], 0)
        del t["row"]
    return {"file": a.file, "sections": rows}


def _wanted(serials: list[str], deep: bool):
    def ok(s: str) -> bool:
        return any(s == w or (deep and s.startswith(w + ".")) for w in serials)
    return ok


def cmd_items(a) -> dict:
    main, toc = _sheets(_load(a.file))
    items = parse_items(main, _title_keys(toc))
    if not a.serial:
        raise Refuse("--serial 로 절을 고르세요(목차는 toc). 전체 문항을 한 번에 읽지 않습니다")
    ok = _wanted(a.serial, a.deep)
    items = [it for it in items if ok(it["serial"]) and not (a.unanswered and it["answer"])]
    return {"file": a.file, "count": len(items), "items": items}


def cmd_fill(a) -> dict:
    data = json.loads(Path(a.answers).read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise Refuse("답 파일은 JSON 객체여야 합니다")
    wb = _load(a.file)
    main, toc = _sheets(wb)
    lay = _layout(main)
    item_rows = {it["row"]: it for it in parse_items(main, _title_keys(toc))}
    toc_rows = {t["serial"]: t for t in parse_toc(toc)}
    errors, writes = [], []
    for k, t in enumerate(data.get("toc") or []):
        serial, ap = str(t.get("serial") or ""), str(t.get("applicable") or "").upper().replace("N/A", "NA")
        if serial not in toc_rows:
            errors.append(f"toc[{k}]: 목차에 없는 일련번호 {serial!r}")
        elif ap not in ("Y", "NA", ""):
            errors.append(f"toc[{k}]: 해당여부는 Y 또는 NA ({serial})")
        else:
            writes.append((toc, toc_rows[serial]["row"], TOC_APPLY, ap or None))
            if "note" in t:
                writes.append((toc, toc_rows[serial]["row"], TOC_NOTE, str(t["note"]) or None))
    for k, it in enumerate(data.get("items") or []):
        try:
            row = int(it.get("row"))
        except (TypeError, ValueError):
            errors.append(f"items[{k}]: row 가 숫자가 아님")
            continue
        ans = str(it.get("answer") or "").upper()
        remark = str(it.get("remark") or "").strip()
        if row not in item_rows:
            errors.append(f"items[{k}]: {row}행은 문항 행이 아님(제목·머리·빈 행)")
        elif ans not in ANSWERS:
            errors.append(f"items[{k}]: 검토는 Y, N, N/A 중 하나({row}행)")
        elif ans == "Y" and not remark:
            errors.append(f"items[{k}]: Y 는 비고에 주석 번호나 본문 위치가 있어야 함({row}행)")
        else:
            writes.append((main, row, COL_ANSWER, ans or None))
            writes.append((main, row, COL_REMARK, remark or None))
    if errors:
        raise Refuse("쓰지 않았습니다. " + " / ".join(errors[:20]) + (f" 외 {len(errors) - 20}건" if len(errors) > 20 else ""))
    for key, pos in (("company", lay["company"]), ("period_end", lay["period"])):
        if data.get(key):
            writes.append((main, pos[0], pos[1], str(data[key])))
            writes.append((toc, 5 if key == "company" else 7, 2, str(data[key])))
    for ws, r, c, v in writes:
        ws.cell(r, c).value = v
    tmp = Path(a.file).with_name("." + Path(a.file).name + ".tmp")
    wb.save(tmp)
    os.replace(tmp, a.file)
    return {"file": a.file, "written": {"toc": len(data.get("toc") or []), "items": len(data.get("items") or [])},
            **_summary(a.file)}


def _summary(path: str) -> dict:
    main, toc = _sheets(_load(path))
    sections = parse_toc(toc)
    chosen = {t["serial"] for t in sections if t["applicable"].upper() == "Y"}
    items = parse_items(main, _title_keys(toc))
    tally = {"Y": 0, "N": 0, "N/A": 0, "": 0}
    for it in items:
        tally[it["answer"].upper() if it["answer"].upper() in tally else ""] += 1
    missing = [{"row": it["row"], "serial": it["serial"], "ref": it["ref"], "text": it["text"][:120], "remark": it["remark"]}
               for it in items if it["answer"].upper() == "N"]
    return {"sections": {"total": len(sections), "applicable": len(chosen),
                         "undecided": sum(1 for t in sections if not t["applicable"])},
            "answers": {"Y": tally["Y"], "N": tally["N"], "N/A": tally["N/A"], "blank": tally[""]},
            "blank_in_applicable": sum(1 for it in items if not it["answer"] and it["serial"] in chosen),
            "not_disclosed": missing}


def cmd_summary(a) -> dict:
    return {"file": a.file, **_summary(a.file)}


def main(argv=None) -> int:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")
        except (AttributeError, ValueError):
            pass
    p = argparse.ArgumentParser(description="공시사항점검표 꺼내기·읽기·채우기")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("list").set_defaults(fn=cmd_list)
    s = sub.add_parser("new"); s.add_argument("kind"); s.add_argument("out"); s.add_argument("--force", action="store_true"); s.set_defaults(fn=cmd_new)
    s = sub.add_parser("toc"); s.add_argument("file"); s.set_defaults(fn=cmd_toc)
    s = sub.add_parser("items"); s.add_argument("file"); s.add_argument("--serial", action="append", default=[])
    s.add_argument("--deep", action="store_true"); s.add_argument("--unanswered", action="store_true"); s.set_defaults(fn=cmd_items)
    s = sub.add_parser("fill"); s.add_argument("file"); s.add_argument("answers"); s.set_defaults(fn=cmd_fill)
    s = sub.add_parser("summary"); s.add_argument("file"); s.set_defaults(fn=cmd_summary)
    a = p.parse_args(argv)
    try:
        print(json.dumps(a.fn(a), ensure_ascii=False))
        return 0
    except Refuse as e:
        print(str(e), file=sys.stderr)
        return 2
    except (OSError, ValueError) as e:
        print(f"{type(e).__name__}: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
