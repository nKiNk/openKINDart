import argparse
import csv
import itertools
import json
import math
import re
import statistics
import sys
from pathlib import Path

MAX_WINDOW = 30
DEFAULT_WINDOWS = "0,1,3,5,10,20,30"
BENCH = {"유가증권": "069500", "코스피": "069500", "KOSPI": "069500",
         "코스닥": "229200", "KOSDAQ": "229200"}
SMALL_N = 8


class Refuse(Exception):
    pass


def _day(v) -> str:
    d = re.sub(r"\D", "", str(v or ""))
    return d[:8] if len(d) >= 8 else ""


def _code(v) -> str:
    m = re.search(r"\d{6}", str(v or ""))
    return m.group(0) if m else ""


def _read_csv(path: Path) -> list[dict]:
    with path.open(encoding="utf-8-sig", newline="") as f:
        return [{(k or "").strip(): (v or "").strip() for k, v in row.items()} for row in csv.DictReader(f)]


def load_prices(folder: Path, code: str) -> list[tuple[str, float]]:
    seen: dict[str, float] = {}
    for p in sorted(folder.glob(f"*{code}*.csv")):
        for row in _read_csv(p):
            d = _day(row.get("거래일") or row.get("date") or row.get("일자"))
            try:
                c = float(str(row.get("종가") or row.get("close") or "").replace(",", ""))
            except ValueError:
                continue
            if d and c > 0:
                seen[d] = c
    return sorted(seen.items())


def _windows(text: str) -> list[int]:
    ws = sorted({int(x) for x in re.split(r"[,\s]+", text.strip()) if x != ""})
    if not ws or ws[0] < 0 or ws[-1] > MAX_WINDOW:
        raise Refuse(f"창은 0~{MAX_WINDOW} 사이 거래일 수입니다(공시 효과는 T+{MAX_WINDOW} 까지만 본다)")
    return ws


def cmd_car(a) -> dict:
    events = _read_csv(Path(a.events))
    if not events:
        raise Refuse("사건 목록이 비었습니다")
    for col in ("종목코드", "공시일", "군"):
        if col not in events[0]:
            raise Refuse(f"사건 목록에 '{col}' 열이 없습니다(필수: 종목코드, 공시일, 군)")
    ws = _windows(a.windows)
    folder = Path(a.prices)
    cache: dict[str, list] = {}

    def prices(code: str):
        if code not in cache:
            cache[code] = load_prices(folder, code)
        return cache[code]

    out, skipped = [], []
    for e in events:
        code, day = _code(e.get("종목코드")), _day(e.get("공시일"))
        bench = _code(e.get("지수코드")) or BENCH.get(e.get("시장", ""), "")
        row = {k: e.get(k, "") for k in ("접수번호", "회사명") if k in e}
        row.update({"종목코드": code, "군": e.get("군", ""), "공시일": day, "지수코드": bench})
        why = ""
        if not code or not day or not e.get("군"):
            why = "종목코드·공시일·군 중 빈 값"
        elif not bench:
            why = "시장(유가증권·코스닥) 또는 지수코드가 없음"
        else:
            ps, bs = prices(code), dict(prices(bench))
            days = [d for d, _ in ps]
            late = str(e.get("장마감후", "")).upper() in ("Y", "YES", "1", "TRUE", "예")
            t = next((i for i, d in enumerate(days) if (d > day if late else d >= day)), None)
            if not ps:
                why = "종목 시세 파일 없음"
            elif not bs:
                why = "지수 시세 파일 없음"
            elif t is None or t == 0:
                why = "공시일 앞뒤 시세가 모자람(T 또는 T-1 없음)"
            elif days[t - 1] not in bs:
                why = "기준일(T-1)의 지수 시세 없음"
            else:
                base_p, base_b = ps[t - 1][1], bs[days[t - 1]]
                row.update({"T": days[t], "기준일": days[t - 1], "기준가": f"{base_p:g}"})
                for k in ws:
                    v = ""
                    if t + k < len(ps) and days[t + k] in bs:
                        v = f"{((ps[t + k][1] / base_p - 1) - (bs[days[t + k]] / base_b - 1)) * 100:.4f}"
                    row[f"CAR_T+{k}"] = v
        if why:
            row["사유"] = why
            skipped.append(row)
        else:
            out.append(row)
    cols = [c for c in ("접수번호", "회사명") if c in events[0]] + ["종목코드", "군", "공시일", "T", "기준일", "기준가", "지수코드"] \
        + [f"CAR_T+{k}" for k in ws] + ["사유"]
    dst = Path(a.out)
    dst.parent.mkdir(parents=True, exist_ok=True)
    with dst.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=cols, extrasaction="ignore")
        w.writeheader()
        w.writerows(out + skipped)
    groups: dict[str, int] = {}
    for r in out:
        groups[r["군"]] = groups.get(r["군"], 0) + 1
    return {"file": str(dst), "events": len(events), "computed": len(out), "skipped": len(skipped),
            "skipped_reasons": sorted({r["사유"] for r in skipped}), "groups": groups, "windows": ws,
            "unit": "CAR 은 % (종목 수익률 - 지수 수익률, 기준 T-1 종가)"}


def _ranks(values: list[float]) -> tuple[list[float], float]:
    order = sorted(range(len(values)), key=lambda i: values[i])
    ranks, ties, i = [0.0] * len(values), 0.0, 0
    while i < len(order):
        j = i
        while j + 1 < len(order) and values[order[j + 1]] == values[order[i]]:
            j += 1
        r = (i + j) / 2 + 1
        for k in range(i, j + 1):
            ranks[order[k]] = r
        t = j - i + 1
        ties += t ** 3 - t
        i = j + 1
    return ranks, ties


def mann_whitney(x: list[float], y: list[float]) -> tuple[float, float]:
    n1, n2 = len(x), len(y)
    if not n1 or not n2:
        return float("nan"), float("nan")
    ranks, ties = _ranks(list(x) + list(y))
    n = n1 + n2
    u = sum(ranks[:n1]) - n1 * (n1 + 1) / 2
    var = n1 * n2 / 12 * ((n + 1) - ties / (n * (n - 1)))
    if var <= 0:
        return u, 1.0
    z = max(0.0, abs(u - n1 * n2 / 2) - 0.5) / math.sqrt(var)
    return u, math.erfc(z / math.sqrt(2))


def _gamma_q(a: float, x: float) -> float:
    if x <= 0:
        return 1.0
    lg = math.lgamma(a)
    if x < a + 1:
        ap, s, d = a, 1 / a, 1 / a
        for _ in range(500):
            ap += 1
            d *= x / ap
            s += d
            if abs(d) < abs(s) * 1e-14:
                break
        return max(0.0, 1 - s * math.exp(-x + a * math.log(x) - lg))
    b, c, d = x + 1 - a, 1e300, 1 / (x + 1 - a)
    h = d
    for i in range(1, 500):
        an = -i * (i - a)
        b += 2
        d = an * d + b
        d = 1e-300 if abs(d) < 1e-300 else d
        c = b + an / c
        c = 1e-300 if abs(c) < 1e-300 else c
        d = 1 / d
        h *= d * c
        if abs(d * c - 1) < 1e-14:
            break
    return min(1.0, math.exp(-x + a * math.log(x) - lg) * h)


def kruskal(groups: list[list[float]]) -> tuple[float, float]:
    groups = [g for g in groups if g]
    n = sum(len(g) for g in groups)
    if len(groups) < 2 or n < 3:
        return float("nan"), float("nan")
    ranks, ties = _ranks([v for g in groups for v in g])
    h, at = 0.0, 0
    for g in groups:
        h += sum(ranks[at:at + len(g)]) ** 2 / len(g)
        at += len(g)
    h = 12 / (n * (n + 1)) * h - 3 * (n + 1)
    corr = 1 - ties / (n ** 3 - n)
    if corr <= 0:
        return 0.0, 1.0
    h /= corr
    return h, _gamma_q((len(groups) - 1) / 2, h / 2)


def _analyse(rows: list[dict], windows: list[str], trim: float | None) -> dict:
    names = sorted({r["군"] for r in rows})
    pairs = list(itertools.combinations(names, 2))
    m = max(1, len(windows) * len(pairs))
    out = {}
    for w in windows:
        by = {g: [] for g in names}
        for r in rows:
            try:
                v = float(r.get(w) or "")
            except ValueError:
                continue
            if trim is None or abs(v) <= trim:
                by[r["군"]].append(v)
        res = {"groups": {g: {"n": len(v), "median": round(statistics.median(v), 4) if v else None,
                              "mean": round(statistics.fmean(v), 4) if v else None} for g, v in by.items()}}
        if len(names) >= 3:
            h, p = kruskal(list(by.values()))
            res["kruskal_wallis"] = {"H": None if math.isnan(h) else round(h, 4), "p": None if math.isnan(p) else round(p, 6)}
        res["pairs"] = []
        for a, b in pairs:
            u, p = mann_whitney(by[a], by[b])
            ok = not math.isnan(p)
            res["pairs"].append({"a": a, "b": b, "U": round(u, 2) if ok else None, "p": round(p, 6) if ok else None,
                                 "p_bonferroni": round(min(1.0, p * m), 6) if ok else None,
                                 "small_sample": min(len(by[a]), len(by[b])) < SMALL_N})
        out[w] = res
    return {"comparisons": m, "windows": out}


def cmd_test(a) -> dict:
    rows = [r for r in _read_csv(Path(a.car)) if r.get("군") and not r.get("사유")]
    if not rows:
        raise Refuse("CAR 표에 계산된 사건이 없습니다")
    windows = [c for c in rows[0] if c.startswith("CAR_T+")]
    if a.windows:
        want = {f"CAR_T+{k}" for k in _windows(a.windows)}
        windows = [c for c in windows if c in want]
    if not windows:
        raise Refuse("CAR_T+k 열이 없습니다")
    if len({r["군"] for r in rows}) < 2:
        raise Refuse("군이 둘 이상이어야 비교할 수 있습니다")
    res = {"file": a.car, "events": len(rows), "unit": "%", "all": _analyse(rows, windows, None),
           "trimmed": {"rule": f"|CAR| > {a.trim:g}% 인 값 제외", **_analyse(rows, windows, a.trim)},
           "notes": ["p 는 근사값(Mann-Whitney 정규근사, Kruskal-Wallis 카이제곱 근사)",
                     "p_bonferroni = p × 비교 횟수(창 수 × 쌍 수). 유의 여부는 이 값으로 말한다",
                     f"small_sample 이 true 인 쌍은 한쪽 군이 {SMALL_N}건 미만이라 근사가 거칠다"]}
    if a.out:
        Path(a.out).write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    return res


def main(argv=None) -> int:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")
        except (AttributeError, ValueError):
            pass
    p = argparse.ArgumentParser(description="공시 뒤 주가 반응: CAR 계산과 집단 비교")
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("car")
    s.add_argument("events"); s.add_argument("--prices", default="."); s.add_argument("--windows", default=DEFAULT_WINDOWS)
    s.add_argument("--out", default="CAR_일자별.csv"); s.set_defaults(fn=cmd_car)
    s = sub.add_parser("test")
    s.add_argument("car"); s.add_argument("--windows", default=""); s.add_argument("--trim", type=float, default=30.0)
    s.add_argument("--out", default=""); s.set_defaults(fn=cmd_test)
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
