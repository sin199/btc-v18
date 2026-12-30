"""Reopen the exported workbook and compare against raw CSVs, including signed net deltas."""
from collections import Counter
from datetime import datetime
from decimal import Decimal
from itertools import chain
from math import isclose
from pathlib import Path
import csv
import gzip
import json
import sys
from zipfile import ZipFile

from openpyxl import load_workbook
from PIL import Image

D = Path(__file__).resolve().parent
P = D/"pulse"
Q = P/"precision"
EPOCH = datetime(1970, 1, 1)
SIGNS = {"多": 1, "空": -1, "无": 0}
CAL = {"先发": "Swap", "等待": "Wait", "冲量": "Pulse"}
WINDOW = {"主窗": "primary", "近期": "recent"}
SIDES = {"全部": "all", "看多": "long", "看空": "short"}


def verify(ok, context):
    if not ok:
        raise ValueError(context)


def rows(path):
    with (gzip.open(path, "rt") if path.suffix == ".gz" else path.open()) as f:
        yield from csv.DictReader(f)


def epoch(t):
    return round((t-EPOCH).total_seconds()*1000) if t else 0


def equal(a, b):
    if b == "" or b is None:
        verify(a is None, (a, b))
    else:
        verify(isclose(float(a), float(b), abs_tol=2e-9, rel_tol=1e-12), (a, b))


def check_ledger(sheet, src, rule):
    tally = Counter()
    for a, b in zip(sheet, rows(src/"results/ledger.csv.gz"), strict=True):
        n, k, m = WINDOW[a[0]], CAL[a[1]], int(a[3])
        t = epoch(a[2])
        verify((n, k, m, t) == (b["window"], b.get("calendar", "Pulse"), int(b["minutes"]), int(b["d"])), t)
        pred, truth = SIGNS[a[4]], SIGNS[a[5]]
        verify([pred, truth, SIGNS[a[7]], SIGNS[a[9]]] == [int(b[x]) for x in (rule, "actual", "X", "B")], t)
        verify([epoch(a[i]) for i in (10, 11, 13, 19)] ==
               [int(b[x]) for x in ("received", "entry_ms", "end_ms", "event")], t)
        verify(t+60000*m == epoch(a[10]) and 0 <= epoch(a[11])-epoch(a[10]) < 10000 and
               0 <= epoch(a[13])-epoch(a[10])-1800000 < 10000, t)
        x, y = Decimal(b["entry"]), Decimal(b["end"])
        equal(a[12], x/100)
        equal(a[14], y/100)
        good = int(pred == truth and pred != 0)
        verify(truth == int(y > x)-int(y < x) and (a[6] == "是") == good, t)
        verify(a[8] == ("相同" if SIGNS[a[7]] == pred else ("改对" if good else "改错")), t)
        gross = pred*10000*(y-x)/x
        fee = Decimal(b["funding"]) if rule == "USD" else pred*Decimal(b["fee"])
        equal(a[15], gross)
        equal(a[16], fee)
        for j, cost in [(17, 7), (18, 15)]:
            equal(a[j], gross-fee-cost*(x+y)/x)
        if rule == "USD":
            verify((a[21] == "是") == (b["source_0"] == "0"), t)
        else:
            equal(a[20], Decimal(b["z"])/10000)
        for side in ("all", "long" if pred == 1 else "short"):
            for month in ("", b["month"]):
                tally[n, k, m, month, side, "n"] += 1
                tally[n, k, m, month, side, "hits"] += good
                tally[n, k, m, month, side, "base"] += int(SIGNS[a[7]] == truth)
                tally[n, k, m, month, side, "net"] += a[17]
    return tally


def check_summary(home, month, reference, pairs):
    for a in month:
        key = WINDOW[a[0]], CAL[a[1]], a[3], a[2], SIDES[a[4]]
        n, c = (reference[key+(k,)] for k in ("n", "hits"))
        verify((n, c) == (a[5], a[7]), key)
        equal(a[8], c/n if n else None)
        equal(a[15], reference[key+("net",)]/n if n else None)
    for a in home[4:12]:
        win, _, name = a[0].split()
        key = WINDOW[win], CAL[name], a[1], ""
        n, c, base, net = [reference[key+("all", k)] for k in ("n", "hits", "base", "net")]
        verify((a[3], a[4]) == (c, n), key)
        equal(a[2], n/(30 if win == "主窗" else 6))
        equal(a[5], c/n)
        for j, side in [(6, "long"), (7, "short")]:
            equal(a[j], reference[key+(side, "hits")]/reference[key+(side, "n")])
        equal(a[8], base/n)
        equal(a[9], net/n)
    for a, b in zip(home[15:17], pairs, strict=True):
        for j, key in enumerate(("n", "issued", "control", "diff", "low", "high"), 1):
            equal(a[j], b[key])


def run(folder):
    file = folder/"btc-usd.xlsx"
    with ZipFile(file) as z:
        verify(z.testzip() is None and not any("externalLinks" in n or "vbaProject" in n for n in z.namelist()), "xlsx")
        for i in range(1, 12):
            xml = z.read(f"xl/worksheets/sheet{i}.xml")
            verify(b"state=\"frozen\"" in xml and b"<f>" not in xml, ("sheet", i))
            if i != 1:
                verify(b"<autoFilter " in xml, ("filter", i))
    with Image.open(folder/"btc-usd.png") as im:
        verify(im.size == (1200, 1740) and im.format == "PNG", "figure")
        im.verify()
    book = load_workbook(file, read_only=True)
    verify(book.properties.creator == "BTC Research", "neutral author")
    sizes = {sh.title: sh.max_row-3 for sh in book.worksheets[1:]}
    verify(len(sizes) == 10 and sizes["固定时点"] == 3400 and sizes["冲量时点"] == 3224 and
           sizes["触线路径"] == sizes["逐笔边界"] == 4680 and sizes["时点配对"] == 806, sizes)

    def table(title):
        return book[title].iter_rows(min_row=4, values_only=True)

    tally = check_ledger(table("固定时点"), D, "USD")
    tally.update(check_ledger(table("冲量时点"), P, "Lead"))
    pairs = [r for r in rows(P/"timing/paired.csv") if r["metric"] == "sustained"]
    home = list(book["结论"].values)
    check_summary(home, table("逐月"), tally, pairs)
    results = {r["rule"]: r for r in rows(Q/"results/summary.csv") if r["window"] == "primary"
               and r["side"] == "all" and r["minutes"] == "5"}
    for a, label in zip(home[30:33], ("Original", "USD", "Lead"), strict=True):
        for j, name in enumerate(("n", "hit", "none", "first_ok", "on_hit", "on_all", "early",
                                  "early_ok", "sustained_ok"), 1):
            equal(a[j], results[label][name])
    for a, r in zip(table("同刻基线"), chain(rows(D/"results/summary.csv"), rows(P/"results/summary.csv")), strict=True):
        verify([WINDOW[a[0]], CAL[a[1]], a[2], a[3], SIDES[a[4]]] ==
               [r["window"], r.get("calendar", "Pulse"), r["rule"], int(r["minutes"]), r["side"]], "baseline")
        for j, k in enumerate(("n", "issued", "correct", "accuracy", "fixed", "spoiled", "priced", "funded",
                               "gross", "funding", "net7", "net15"), 5):
            equal(a[j], r[k])
    for a, r in zip(table("独立行情"), chain(rows(D/"results/waves.csv"), rows(P/"results/waves.csv")), strict=True):
        verify(a[6] == sum(a[7:10]) and a[10] == sum(a[8:10]) and a[2] == r["rule"], "wave")
        equal(a[7], r.get("hits", r.get("covered")))
        equal(a[11], a[7]/a[6])
    for a, r in zip(table("触线路径"), rows(P/"timing/paths.csv.gz"), strict=True):
        verify(epoch(a[2]) == int(r["d"]) and a[3] == int(r["minutes"]) and
               (a[5] == "是") == int(r["sustained"]) and epoch(a[14]) == int(r["touch"]), "path")
    for a, r in zip(table("时点配对"), rows(P/"matched.csv"), strict=True):
        verify((epoch(a[1]), epoch(a[3])) == (int(r["d"]), int(r["match"])), "control")
    for a, r in zip(table("先触表现"), rows(Q/"results/summary.csv"), strict=True):
        for j, k in enumerate(("n", "hit", "none", "first_ok", "on_hit", "on_all", "final_ok", "first_only", "final_only",
                               "early", "early_ok", "sustained", "sustained_ok", "matched", "before_anchor",
                               "same_wave", "excluded"), 4):
            equal(a[j], r[k])
    for a, r in zip(table("逐笔边界"), rows(Q/"results/paths.csv.gz"), strict=True):
        verify([epoch(a[i]) for i in (2, 10, 14, 17, 19)] ==
               [int(r[x]) for x in ("d", "entry_ms", "first_ms", "touch", "wave_ms")], "boundary ticks")
        verify(SIGNS[a[5]] == int(r["sign"]) and (a[7] == "是") == int(r["early"]), "boundary result")
        for j, k in [(12, "low_ms"), (13, "high_ms")]:
            equal(a[j], int(r[k])/1000 if int(r["sign"]) else None)
    for a, r in zip(table("事件重合"), rows(Q/"results/overlap.csv"), strict=True):
        verify(a[4] == sum(a[5:9]) == a[9]+a[13] == a[10]+a[14] and a[7] == int(r["both"]), "event accounting")
    book.close()
    print(json.dumps(dict(sheets=sizes, errors=0), ensure_ascii=False, indent=2, sort_keys=True))


if __name__ == "__main__":
    run(Path(sys.argv[1]))
