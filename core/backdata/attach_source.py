from __future__ import annotations

import csv
import io

SHEET_PREFIX = "＃"
TAB_COLOR = "B8860B"
MAX_CELLS = 40_000


def sheet_title(filename: str, sheet: str = "", nsheets: int = 1) -> str:
    stem = filename.rsplit(".", 1)[0]
    name = SHEET_PREFIX + stem + (f"·{sheet}" if nsheets > 1 and sheet else "")
    return name[:31]


def _overwrite(ws, grid: list[list], fmts: dict | None = None) -> None:
    old_r, old_c = ws.max_row, ws.max_column
    new_r = len(grid)
    new_c = max((len(row) for row in grid), default=0)
    for r in range(1, max(old_r, new_r) + 1):
        row = grid[r - 1] if r <= new_r else []
        for c in range(1, max(old_c, new_c) + 1):
            v = row[c - 1] if c <= len(row) else None
            cell = ws.cell(r, c)
            cell.value = v
            f = (fmts or {}).get((r, c))
            if f and f != "General":
                cell.number_format = f


def _xlsx_grids(data: bytes) -> list[tuple[str, list[list], dict]]:
    import openpyxl
    wb = openpyxl.load_workbook(io.BytesIO(data), data_only=True)
    out = []
    for ws in wb.worksheets:
        if ws.sheet_state != "visible":
            continue
        grid = [[c.value for c in row] for row in ws.iter_rows()]
        fmts = {(c.row, c.column): c.number_format for row in ws.iter_rows()
                for c in row if c.value is not None and c.number_format != "General"}
        out.append((ws.title, grid, fmts))
    return out


def _csv_grid(data: bytes) -> list[list]:
    for enc in ("utf-8-sig", "cp949", "utf-8"):
        try:
            text = data.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    else:
        text = data.decode("utf-8", errors="replace")
    return [row for row in csv.reader(io.StringIO(text))]


def load_source(wb, filename: str, data: bytes) -> str:
    low = filename.lower()
    if low.endswith(".csv"):
        grids = [("", _csv_grid(data), {})]
    elif low.endswith(".xlsx"):
        grids = _xlsx_grids(data)
    else:
        raise ValueError(f"소스로 실을 수 없는 형식: {filename}")
    first = ""
    for sname, grid, fmts in grids:
        if sum(len(r) for r in grid) > MAX_CELLS:
            continue
        title = sheet_title(filename, sname, nsheets=len(grids))
        ws = wb[title] if title in wb.sheetnames else wb.create_sheet(title)
        _overwrite(ws, grid, fmts)
        ws.sheet_properties.tabColor = TAB_COLOR
        first = first or title
    if not first:
        raise ValueError(f"소스가 너무 큽니다({filename}) — 시트로 싣지 않음")
    return first


def ledger_add(wb, rows: list[dict]) -> None:
    from core.codec import dsd_codec as dc
    if dc.BACKDATA_SHEET not in wb.sheetnames:
        dc.write_backdata_sheet(wb, [])
    ws = wb[dc.BACKDATA_SHEET]
    pos = {}
    for r in range(2, ws.max_row + 1):
        k = (str(ws.cell(r, 1).value or ""), str(ws.cell(r, 2).value or ""))
        if k[0]:
            pos[k] = r
    for row in rows:
        key = (str(row.get("record_key") or ""), str(row.get("field") or ""))
        at = pos.get(key) or ws.max_row + (1 if ws.cell(ws.max_row, 1).value or ws.max_row > 1 else 0)
        if at == 1:
            at = 2
        for i, col in enumerate(dc.BACKDATA_COLS, 1):
            ws.cell(at, i, row.get(col, ""))
        pos[key] = at
