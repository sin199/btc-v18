"""Read back the Excel file and compare the six tabs to pinned numeric evidence."""
from datetime import timedelta, timezone
from math import isclose
from pathlib import Path
from zipfile import ZipFile
import sys
import openpyxl

from .common import HERE, digest, ensure, verify, write_json
from .portable import table

SIGN = {"多": 1, "空": -1, "无": 0}
WINDOW = {"主窗": "primary", "近期": "recent"}
LABEL = {"合计": "all", "多": "long", "空": "short"}
METHOD = {"加入期权": "Flow", "不含净量": "Control", "滞后5分": "Stale", "前15分": "Prior",
          "原永续": "Base", "原季度": "First", "双类同向": "Agree"}
EXPECTED = {"结论": 112, "多空与时效": 336, "改向对照": 1024, "波段漏报": 336,
            "逐月": 1728, "逐条核对": 3684}


def numeric(value, target):
    if target == "" or target is None:
        ensure(value is None, "empty cell")
    else:
        ensure(isclose(float(value), float(target), abs_tol=1e-9, rel_tol=1e-10), (value, target))


def stamp(dt):
    return round(dt.replace(tzinfo=timezone.utc).timestamp()*1000)


def check_detail(cells, r):
    ensure((stamp(cells[2]), cells[3]-cells[2], int(cells[4]), stamp(cells[5])) ==
           (int(r["d"]), timedelta(hours=8), int(r["minutes"]), int(r["entry_ms"])), "display times")
    numeric(cells[6], int(r["entry"])/100)
    numeric(cells[20], int(r["end"])/100)
    for j, key in [(7, "Flow"), (8, "Control"), (9, "Base"), (10, "Agree"), (11, "side"),
                   (16, "dir_1"), (17, "dir_5"), (18, "dir_15"), (19, "actual")]:
        ensure(SIGN[cells[j]] == int(r[key]), "display sign")
    event = ("未触线" if r["side"] == "0" else
             ("判" if r["Flow"] == r["Control"] else "改")+("对" if r["Flow"] == r["side"] else "错"))
    ensure(cells[12] == event and (cells[14] == "是") == (int(r["pre"]) >= 0) and
           (cells[15] == "是") == bool(int(r["ready"])), "path notes")
    numeric(cells[13], None if r["first_min"] == "-1" else r["first_min"])
    side = int(r["Flow"])
    before = side*float(r["move"])
    carry = side*float(r["expense"])
    numeric(cells[21], before)
    numeric(cells[22], carry)
    for i, cost in [(23, 7), (24, 15)]:
        numeric(cells[i], before-carry-cost*float(r["turns"]) if side else None)


def run(file, dest):
    verify("RESULT", "LOCK")
    with ZipFile(file) as zipfile:
        ensure(zipfile.testzip() is None and all("externalLinks/" not in s and not s.endswith(".bin")
                                               for s in zipfile.namelist()), "workbook integrity")
    book = openpyxl.load_workbook(file, read_only=True, data_only=False)
    ensure(list(EXPECTED) == book.sheetnames, "worksheet names")
    root = HERE/"results"
    columns = {"结论": "sent resolved first_right first_rate first_per_sent end_rate net7_bp net15_bp",
               "多空与时效": "sent resolved no_touch first_right first_rate before too_fast strict rate_1 rate_5 rate_15 end_rate",
               "改向对照": "n corrected broken change delta",
               "波段漏报": "waves right opposite silent missed recall correct_by_anchor",
               "逐月": "sent resolved first_right first_rate first_per_sent end_rate net7_bp net15_bp"}
    files = {"结论": "summary.csv", "多空与时效": "summary.csv", "改向对照": "paired.csv",
             "波段漏报": "waves.csv", "逐月": "monthly.csv", "逐条核对": "paths.csv.gz"}
    checked = 0
    for name, count in EXPECTED.items():
        sh = book[name]
        ensure(sh.max_row == count+3, (name, "size"))
        ref = table(root/files[name])
        if name in ("结论", "多空与时效", "波段漏报"):
            ref = [r for r in ref if r["method"] in METHOD.values() and (name != "结论" or r["side"] == "all")]
        for cells, r in zip(sh.iter_rows(min_row=4), ref, strict=True):
            ensure(not any(c.data_type == "f" for c in cells), "formula")
            row = [c.value for c in cells]
            ensure(WINDOW[row[0]] == r["window"] and row[1] == r["clock"], "displayed schedule")
            checked += len(cells)
            if name == "逐条核对":
                check_detail(row, r)
                continue
            if name == "改向对照":
                ensure(int(row[2]) == int(r["minutes"]) and METHOD.get(row[5], row[5]) == r["control"] and
                       (row[3] == "全量") == (r["subset"] == "all") and
                       (row[4] == "首触") == (r["measure"] == "first"), "pair")
            else:
                ensure(METHOD[row[2]] == r["method"] and int(row[3]) == int(r["minutes"]), "summary")
                if name != "结论":
                    ensure(LABEL[row[5 if name == "逐月" else 4]] == r["side"], "direction group")
                if name == "逐月":
                    ensure(row[4] == r["month"], "month")
            fields = columns[name].split()
            for value, label in zip(row[-len(fields):], fields, strict=True):
                numeric(value, r[label])
    book.close()
    out = dict(sha256=digest(file), reviewed_cells=checked, rows=EXPECTED, errors=0)
    write_json(dest, out)
    print(out)


if __name__ == "__main__":
    run(*map(Path, sys.argv[1:]))
