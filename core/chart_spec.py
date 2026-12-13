from __future__ import annotations

import json

KINDS = ("bar", "line", "barh", "gantt")

_PD_LINES = ["def _pd(v):",
             "    import re as _re",
             "    d = _re.sub(r'\\D', '', str(v))[:8]",
             "    from datetime import datetime as _dt",
             "    return _dt(int(d[:4]), int(d[4:6]), int(d[6:8]))"]


def _s(value) -> str:
    return json.dumps(value, ensure_ascii=False)


def problem_with(spec) -> str:
    if not isinstance(spec, dict):
        return "spec 은 객체여야 합니다"
    if spec.get("panels"):
        panels = spec["panels"]
        if not isinstance(panels, list) or not 1 <= len(panels) <= 4:
            return "panels 는 1~4개의 spec 배열입니다"
        return next((m for m in (problem_with(p) for p in panels) if m), "")
    kind = str(spec.get("kind") or "bar").lower()
    if kind not in KINDS:
        return f"kind 는 {', '.join(KINDS)} 중 하나입니다"
    if not spec.get("csv"):
        return "csv 경로가 필요합니다"
    if kind == "gantt":
        if not (spec.get("label") and spec.get("start") and spec.get("end")):
            return "gantt 는 label·start·end 열이 필요합니다"
        return ""
    if not spec.get("x") or not spec.get("series"):
        return "x 열과 series 열이 필요합니다"
    return ""


def _draw(spec: dict, ax: str) -> list[str]:
    kind = str(spec.get("kind") or "bar").lower()
    series = spec.get("series") or []
    if isinstance(series, str):
        series = [series]
    x, group = str(spec.get("x") or ""), str(spec.get("group") or "")
    divide = float(spec.get("divide") or 1)
    lines = ["rows = list(csv.DictReader(open(%s, encoding='utf-8-sig')))" % _s(str(spec["csv"])),
             "def num(v):",
             "    try: return float(str(v).replace(',', ''))/%r" % divide,
             "    except Exception: return None"]
    if kind == "gantt":
        lines += ["import matplotlib.dates as mdates", *_PD_LINES,
                  "for i, r in enumerate(rows):",
                  "    a, b = _pd(r[%s]), _pd(r[%s])" % (_s(str(spec["start"])), _s(str(spec["end"]))),
                  "    {ax}.barh(i, mdates.date2num(b) - mdates.date2num(a), left=mdates.date2num(a), height=0.5, alpha=.65)".format(ax=ax),
                  "    {ax}.text(mdates.date2num(a), i + 0.32, str(r[{lab}]), fontsize=9)".format(ax=ax, lab=_s(str(spec["label"]))),
                  "{ax}.set_yticks([]); {ax}.xaxis_date(); {ax}.grid(axis='x', alpha=.3)".format(ax=ax),
                  "xs = []; _idx_axis = False"]
    else:
        lines += ["xs = []", "for r in rows:",
                  "    if r[%s] not in xs: xs.append(r[%s])" % (_s(x), _s(x)),
                  "import numpy as _np", "idx = _np.arange(len(xs))", "plots = []"]
        if group:
            lines += ["groups = []", "for r in rows:",
                      "    if r[%s] not in groups: groups.append(r[%s])" % (_s(group), _s(group)),
                      "for col in %s:" % _s(list(series)),
                      "    for g in groups:",
                      "        ys = [next((num(r[col]) for r in rows if r[%s]==xv and r[%s]==g), None) for xv in xs]" % (_s(x), _s(group)),
                      "        plots.append((f'{col} · {g}', ys))"]
        else:
            lines += ["for col in %s:" % _s(list(series)),
                      "    ys = [next((num(r[col]) for r in rows if r[%s]==xv), None) for xv in xs]" % _s(x),
                      "    plots.append((col, ys))"]
        if kind in ("bar", "barh"):
            call = "bar" if kind == "bar" else "barh"
            lines += ["_idx_axis = True", "xv_axis = idx", "w = 0.8 / max(1, len(plots))",
                      "for k, (lab, ys) in enumerate(plots):",
                      "    {ax}.{call}(idx - 0.4 + w*(k+0.5), [y or 0 for y in ys], w, label=lab)".format(ax=ax, call=call),
                      ("{ax}.set_xticks(idx); {ax}.set_xticklabels(xs)" if kind == "bar"
                       else "{ax}.set_yticks(idx); {ax}.set_yticklabels(xs)").format(ax=ax)]
        elif spec.get("x_is_date"):
            lines += [*_PD_LINES, "_idx_axis = False", "xv_axis = [_pd(v) for v in xs]",
                      "for lab, ys in plots:",
                      "    {ax}.plot(xv_axis, ys, linewidth=1.2, label=lab)".format(ax=ax),
                      "fig.autofmt_xdate()"]
        else:
            lines += ["_idx_axis = False", "xv_axis = xs",
                      "for lab, ys in plots:",
                      "    {ax}.plot(xs, ys, marker='o', label=lab)".format(ax=ax),
                      "if len(xs) > 12: plt.setp({ax}.get_xticklabels(), rotation=45, ha='right')".format(ax=ax)]
        band = spec.get("band")
        if isinstance(band, dict) and band.get("low") and band.get("high"):
            lines += ["lo = [next((num(r[%s]) for r in rows if r[%s]==xv), None) for xv in xs]" % (_s(str(band["low"])), _s(x)),
                      "hi = [next((num(r[%s]) for r in rows if r[%s]==xv), None) for xv in xs]" % (_s(str(band["high"])), _s(x)),
                      "{ax}.fill_between(xv_axis, [v or 0 for v in lo], [v or 0 for v in hi], alpha=.15, label={lab})".format(
                          ax=ax, lab=_s(str(band.get("label") or "범위")))]
        if spec.get("annotate_last"):
            lines += ["for lab, ys in plots:",
                      "    _last = next(((i, y) for i, y in reversed(list(enumerate(ys))) if y is not None), None)",
                      "    if _last: {ax}.annotate(format(_last[1], ',.0f'), (xv_axis[_last[0]], _last[1]), textcoords='offset points', xytext=(4, 4), fontsize=9)".format(ax=ax)]
        sec = spec.get("secondary")
        if isinstance(sec, dict) and sec.get("column"):
            lines += ["_ax2 = {ax}.twinx()".format(ax=ax),
                      "ys2 = [next((num(r[%s]) for r in rows if r[%s]==xv), None) for xv in xs]" % (_s(str(sec["column"])), _s(x)),
                      "_ax2.plot(xv_axis, ys2, color='#d62728', linewidth=1.2, label=%s)" % _s(str(sec.get("label") or sec["column"])),
                      "_ax2.set_ylabel(%s)" % _s(str(sec.get("ylabel") or "")),
                      "_ax2.legend(loc='upper right')"]
        lines += ["{ax}.legend(loc='upper left'); {ax}.grid(axis='y', alpha=.3)".format(ax=ax),
                  "{ax}.axhline(0, color='#999', linewidth=.8)".format(ax=ax)]
    for h in spec.get("hlines") or []:
        if isinstance(h, dict) and h.get("y") is not None:
            y = float(h["y"]) / divide
            lines.append("{ax}.axhline({y!r}, color={c}, linestyle='--', linewidth=1)".format(ax=ax, y=y, c=_s(str(h.get("color") or "#c44"))))
            if h.get("label"):
                lines.append("{ax}.text(0.01, {y!r}, {lab}, transform={ax}.get_yaxis_transform(), fontsize=9, va='bottom')".format(
                    ax=ax, y=y, lab=_s(str(h["label"]))))
    for v in spec.get("vlines") or []:
        if isinstance(v, dict) and v.get("x") is not None:
            xv = str(v["x"])
            if kind == "gantt" or spec.get("x_is_date"):
                lines += [*_PD_LINES, "_xv = _pd(%s)" % _s(xv)]
            else:
                lines.append("_xv = (xs.index(%s) if (%s in xs and _idx_axis) else (%s if %s in xs else None))" % (
                    _s(xv), _s(xv), _s(xv), _s(xv)))
            lines.append("if _xv is not None: {ax}.axvline(_xv, color={c}, linestyle=':', linewidth=1)".format(
                ax=ax, c=_s(str(v.get("color") or "#888"))))
            if v.get("label"):
                lines.append("if _xv is not None: {ax}.text(_xv, 0.98, {lab}, transform={ax}.get_xaxis_transform(), fontsize=8, rotation=90, va='top', ha='right')".format(
                    ax=ax, lab=_s(str(v["label"]))))
    if spec.get("title"):
        lines.append("{ax}.set_title({t})".format(ax=ax, t=_s(str(spec["title"]))))
    if spec.get("ylabel"):
        lines.append("{ax}.set_ylabel({t})".format(ax=ax, t=_s(str(spec["ylabel"]))))
    return lines


def to_code(spec: dict) -> str:
    problem = problem_with(spec)
    if problem:
        raise ValueError(problem)
    panels = spec.get("panels")
    out = ["import csv"]
    if panels:
        n = len(panels)
        out.append("fig, axes = plt.subplots(%d, 1, figsize=(%s, %s))" % (n, spec.get("width", 13), spec.get("height", 4.5 * n)))
        out.append("axes = list(axes) if %d > 1 else [axes]" % n)
        for i, p in enumerate(panels):
            out += ["# --- panel %d ---" % (i + 1)] + _draw(p, "axes[%d]" % i)
    else:
        out.append("fig, ax = plt.subplots(figsize=(%s, %s))" % (spec.get("width", 12), spec.get("height", 6)))
        out += _draw(spec, "ax")
    out.append("fig.tight_layout()")
    if spec.get("out"):
        out.append("fig.savefig(output_dir / %s, dpi=150)" % _s(str(spec["out"])))
    return "\n".join(out) + "\n"
