"""Read the finished XLSX through an independent library and check against raw ledgers."""
from collections import Counter
from datetime import datetime, timezone
from decimal import Decimal
from math import isclose
from pathlib import Path
import json
import sys
from zipfile import ZipFile

from openpyxl import load_workbook
from PIL import Image

from .portable import rows, keymap, verify, check

LAYOUT = {"结论": (24, 11), "逐月": (75, 22), "输入滞后": (15, 15), "删选上限": (15, 16),
          "同刻对照": (91, 16), "波动配对": (11, 12), "逐条": (1779, 26), "输入": (891, 17),
          "口径": (18, 6)}
NAMES = {"主窗": "primary", "近期": "recent"}
DIRECTIONS = {"多": 1, "空": -1, "未触线": 0}
STATUSES = {"同向": "same", "翻向": "flip", "共同净量为零": "zero", "排名不足": "rank"}


def stamp(dt):
    verify(isinstance(dt, datetime), "typed timestamps")
    return int(round(dt.replace(tzinfo=timezone.utc).timestamp()*1000))


def match(value, expected):
    if expected is None:
        verify(value is None, "nonblank")
    else:
        verify(isclose(float(value), float(expected), rel_tol=1e-12, abs_tol=1e-10), (value, expected))


def validate(folder, out):
    result = check()
    with Image.open(folder/"QF01.png") as img:
        verify(img.size == (1200, 1740), "figure dimensions")
        img.verify()
    f = folder/"QF01.xlsx"
    with ZipFile(f) as zipfile:
        verify(zipfile.testzip() is None, "corrupt zip")
        for path in zipfile.namelist():
            verify("external" not in path.lower() and not path.endswith(".bin"), path)
            if path.endswith(".rels"):
                verify(b'TargetMode="External"' not in zipfile.read(path), path)
    wb = load_workbook(f, read_only=True, data_only=False)
    verify(wb.sheetnames == list(LAYOUT) and wb.properties.creator == "BTC Research", "metadata")
    rows_by_name = {}
    for sheet in wb:
        verify((sheet.max_row, sheet.max_column) == LAYOUT[sheet.title], sheet.title)
        data = []
        for line in sheet:
            verify(all(c.data_type not in ("e", "f") for c in line), "dynamic content")
            data.append(tuple(c.value for c in line))
        rows_by_name[sheet.title] = data
    wb.close()
    calls = {int(r["d"]): r for r in rows("lock/calls.csv") if r["clock"] == "Q"}
    updates = {int(r["d"]): int(r["First"]) for r in rows("versions/calls.csv") if r["clock"] == "Q"}
    ages = {int(r["d"]): r for r in rows("versions/age.csv")}
    exact = keymap((r for r in rows("exact/times.csv.gz") if r["clock"] == "Q"), ("d", "minutes"))
    lag = keymap(rows("lag/inputs.csv.gz"), ("d", "lag_input"))
    rate = {int(x["event_ms"]): Decimal(x["rate"])*Decimal(x["mark"])*100
            for x in rows("../onset_clock/settlements.csv")}
    fees = {(r["d"], r["minutes"]): int(r["event"]) for r in rows("results/joined.csv.gz")
            if r["clock"] == "Q" and r["minutes"] in ("2", "5")}
    monthly = {}
    for row in rows_by_name["逐条"][3:]:
        d, m = stamp(row[1]), int(row[3])
        k = (str(d), str(m))
        x = exact.pop(k)
        pred = int(x["First"])
        base = int(calls[d]["Base"])
        actual = int(x["actual"])
        first = int(x["side_exact"])
        a, b = int(x["entry"]), int(x["end"])
        verify(NAMES[row[0]] == x["window"] and stamp(row[2]) == d+28800000 and
               DIRECTIONS[row[4]] == pred and DIRECTIONS[row[5]] == base and
               stamp(row[6]) == int(x["entry_ms"]) and stamp(row[8]) == int(x["end_ms"]) and
               round(row[7]*100) == a and round(row[9]*100) == b, ("receipt", k))
        verify(DIRECTIONS[row[10]] == first and row[11] == ("未触线" if not first else "对" if first == pred else "错")
               and row[12] == ("对" if actual == pred else "错") and
               row[13] == (int(x["first_exact"]) if first else None), ("direction", k))
        verify([r == "是" for r in row[14:17]] == [int(x["before_exact"]) >= 0, bool(int(x["timely"])),
                                                  bool(int(x["strict_exact"]))], ("lead", k))
        verify(row[17] == ("同向" if int(x["covered"]) else "反向" if int(x["opposite"]) else "未匹配")
               and (stamp(row[18]) if row[18] else 0) ==
               int(x["valid_wave"])*int(x["wave_start"]), ("coverage", k))
        verify(STATUSES[row[19]] == lag[str(d), "1"]["status"] and
               STATUSES[row[20]] == lag[str(d), "5"]["status"] and DIRECTIONS[row[21]] == updates[d], "lag")
        move = (b-a)*pred*10000/a
        funding = float(rate.get(fees.pop(k), 0)*pred*10000/a)
        match(row[22], move)
        match(row[23], funding)
        for col, cost in ((24, 7), (25, 15)):
            match(row[col], move-funding-cost*(a+b)/a)
        tally = monthly.setdefault((x["window"], x["month"], m), Counter())
        tally.update(n=1, long=int(pred > 0), short=int(pred < 0), first=int(first == pred), live=int(first != 0),
                     close=int(pred == actual), base=int(base == actual), strict=int(x["strict_exact"]),
                     wave=int(x["covered"]), opposite=int(x["opposite"]), one=int(row[19] == "同向"),
                     five=int(row[20] == "同向"), flips=int(pred != updates[d]), net7=row[24], net15=row[25])
    verify(not exact and not fees, "missing receipt")
    for r in rows_by_name["逐月"][3:]:
        t = monthly.pop((NAMES[r[0]], r[1], r[2]))
        n = t["n"]
        expected = [n, t["long"], t["short"], t["first"], t["live"], n-t["live"],
                    t["first"]/t["live"] if t["live"] else None, t["first"]/n, t["close"], t["close"]/n,
                    t["base"]/n, t["strict"], t["wave"], t["opposite"], t["one"], t["five"], t["flips"],
                    t["net7"]/n, t["net15"]/n]
        for v, u in zip(r[3:], expected, strict=True):
            match(v, u)
    verify(not monthly, "monthly ledger")
    for r in rows_by_name["输入"][3:]:
        d = stamp(r[1])
        src, age = calls.pop(d), ages.pop(d)
        verify(NAMES[r[0]] == src["window"] and r[2:4] == (age["u_contract"], age["c_contract"]), "contract")
        match(r[4], int(age["age_ms"])/1000)
        for i, k in enumerate(("p", "u", "c", "q"), 5):
            match(r[i], int(src[k])/10000)
        match(r[11], int(src["z_First"])/1e8)
        verify(r[9:11] == (int(src["n"]), int(src["ge"])) and DIRECTIONS[r[12]] == int(src["First"])
               and DIRECTIONS[r[13]] == updates.pop(d) and (r[14] == "是") == bool(int(age["any_changed"]))
               and STATUSES[r[15]] == lag[str(d), "1"]["status"] and STATUSES[r[16]] == lag[str(d), "5"]["status"],
               "input")
    verify(not (ages or calls or updates), "input rows")
    for r in rows_by_name["结论"][6:10]:
        t = result["scores"][NAMES[r[0]]+"/"+str(r[1])]
        n = t["n"]
        for v, u in zip(r[2:], [n, t["first_right"], t["enrolled"], t["no_hit"], t["first_right"]/t["enrolled"],
                                t["first_right"]/n, t["end_ok"]/n, t["reference"]/n, t["strict_exact"]], strict=True):
            match(v, u)
    for r in rows_by_name["删选上限"][3:]:
        metric = {"只看末价": "end", "只看首触": "first", "两者同时": "joint"}[r[2]]
        method = {"季度＋永续": "First", "仅永续": "Base"}[r[1]]
        ceiling = result["limits"]["/".join((NAMES[r[0]], method, metric))]
        verify(r[7] == ceiling == r[5]+r[6] == r[4]+r[9], "retention")
        match(r[8], ceiling*20/r[4])
    with out.open("x") as target:
        json.dump(dict(sheets=len(LAYOUT), inputs=888, prices=1776, month_delay_rows=72,
                       retention_rows=12, formulas=0, external_links=0, errors=0), target, sort_keys=True, indent=2)
        target.write("\n")


if __name__ == "__main__":
    validate(*map(Path, sys.argv[1:]))
