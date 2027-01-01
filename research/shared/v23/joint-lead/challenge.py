"""Exercise the shared gate on copies only. A different failure must not count as detection."""
import csv
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile


def write_rows(path, change):
    with path.open(newline="") as src:
        reader = csv.DictReader(src)
        fields, rows = reader.fieldnames, list(reader)
    change(rows)
    with path.open("w", newline="") as dst:
        writer = csv.DictWriter(dst, fields, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def run(directory):
    gate = Path(__file__).resolve().parent.parent/"workflow/gate.py"
    return subprocess.run([sys.executable, "-B", str(gate), "--draft", str(directory)],
                          capture_output=True, text=True, timeout=30)


def main(draft, report):
    changes = [
        ("future_feature", "locked", "LOOKAHEAD",
         lambda r: r[0].update(feature_end=int(r[0]["t"])+1)),
        ("train_boundary", "locked", "EMBARGO",
         lambda r: r[0].update(train_last=int(r[0]["train_cut"])-7*86400000)),
        ("missing_slow", "observed", "MISSING",
         lambda r: r.pop(next(i for i, row in enumerate(r) if row["delay"] == "5"))),
        ("mistimed_fill", "observed", "QUOTE_CLOCK",
         lambda r: r[0].update(entry_at=int(r[0]["t"])+int(r[0]["delay"])*60000+10000)),
        ("omit_cost", "observed", "COST",
         lambda r: r[0].update(net14=float(r[0]["net14"])+14)),
        ("fake_hit", "observed", "HIT",
         lambda r: r[0].update(hit=1-int(r[0]["hit"]))),
    ]
    run(draft).check_returncode()
    detected = {}
    with tempfile.TemporaryDirectory(dir=draft.parent) as scratch:
        for name, table, code, change in changes:
            path = Path(scratch)/name
            shutil.copytree(draft, path)
            write_rows(path/(table+".csv"), change)
            result = run(path)
            if result.returncode == 0 or f"ValueError: {code} " not in result.stderr:
                raise ValueError((name, result.returncode, result.stderr[-160:]))
            detected[name] = code
    with report.open("x") as dst:
        json.dump(dict(clean="pass", rejected=detected), dst, indent=2)
        dst.write("\n")


if __name__ == "__main__":
    main(*map(Path, sys.argv[1:]))
