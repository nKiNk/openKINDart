from __future__ import annotations

SYSTEM_SHEETS = {"작업안내", "코드표", "_입력맵", "_원본", "_백데이터",
                 "기재상의주의", "유사사례", "첨부서류"}


def _is_system(name: str) -> bool:
    return name in SYSTEM_SHEETS or name.startswith("＃")


def carry_over(old_wb, new_wb) -> dict:
    out = {"sheets": 0, "cells": 0, "repeat_rows": 0, "skipped": []}
    for ws_old in old_wb.worksheets:
        name = ws_old.title
        if name == "_반복행":
            if name in new_wb.sheetnames:
                ws_new = new_wb[name]
                for r in range(2, ws_old.max_row + 1):
                    rid = ws_old.cell(r, 1).value
                    try:
                        int(str(rid).strip())
                    except (TypeError, ValueError):
                        continue
                    ws_new.append([ws_old.cell(r, c).value for c in range(1, 6)])
                    out["repeat_rows"] += 1
            continue
        if _is_system(name):
            continue
        if name in new_wb.sheetnames:
            ws_new = new_wb[name]
            maxr, maxc = ws_new.max_row, ws_new.max_column
            for row in ws_old.iter_rows():
                for c in row:
                    if c.value is None:
                        continue
                    if c.column > maxc or c.row > maxr:
                        tgt = ws_new.cell(c.row, c.column)
                        if tgt.value is None:
                            tgt.value = c.value
                            out["cells"] += 1
        else:
            ws_c = new_wb.create_sheet(name)
            for row in ws_old.iter_rows():
                for c in row:
                    if c.value is not None:
                        ws_c.cell(c.row, c.column).value = c.value
            for k, dim in ws_old.column_dimensions.items():
                if dim.width:
                    ws_c.column_dimensions[k].width = dim.width
            out["sheets"] += 1
    return out
