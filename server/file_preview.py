from fastapi import HTTPException

def sheet(target, limit_rows=300, limit_cols=40):
    if target.suffix.lower() not in (".xlsx", ".xlsm"):
        raise HTTPException(400, f"표로 읽을 수 있는 형식이 아닙니다: {target.suffix}")
    try:
        import openpyxl
        wb = openpyxl.load_workbook(target, data_only=True, read_only=True)
    except Exception as e:
        raise HTTPException(400, f"엑셀을 읽지 못했습니다: {type(e).__name__}")
    sheets, truncated = [], False
    for name in wb.sheetnames:
        if name.startswith("_"):
            continue
        ws = wb[name]
        rows = []
        for r in ws.iter_rows(max_row=limit_rows, max_col=limit_cols, values_only=True):
            rows.append(["" if v is None else str(v) for v in r])
        while rows and not any(c for c in rows[-1]):
            rows.pop()
        if (ws.max_row or 0) > limit_rows or (ws.max_column or 0) > limit_cols:
            truncated = True
        sheets.append({"name": name, "rows": rows,
                       "size": [ws.max_row or 0, ws.max_column or 0]})
    wb.close()
    return {"ok": True, "file": target.name, "sheets": sheets, "truncated": truncated}


def document(target):
    from core import preview
    if not preview.supported(target.suffix.lower()):
        raise HTTPException(400, "미리보기를 지원하지 않는 형식입니다.")
    try:
        return {"ok": True, "file": target.name, **preview.blocks_for(target.suffix.lower(), target.read_bytes())}
    except Exception as exc:
        raise HTTPException(400, "문서를 읽지 못했습니다: " + str(exc)) from exc
