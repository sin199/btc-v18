"""Convert pinned LC03 historical results to V23 replay inputs, offline."""

import argparse
import csv
import hashlib
import io
import json
from pathlib import Path

REVISION = "a232a4d9a2e0117a5302c4a92922b488d669e859"
SHA256 = {
    "out/calls.csv": "727af709a56a1f3a4bfb305b336868827b2ec5769c844beddb80d9cac9921afb",
    "out/fit.csv": "5f49a2a8f8dcb9274b10315023b674466ca99e1e1ae7b92435f68a06d9d244bb",
    "out/paths.csv": "067d740806471fb5adbfbd7061a388eb94ea5508cf8b7757709daf685ad4d087",
    "out/summary.csv": "85dd03f5da61f8c62b39b1cd14ccaf62eed2ea5aa4efbe59a52e5034d72d611f",
    "../lead-side/out/fit.csv": "33415c0909412662bfb44a9e23cbf89932d57e4f771f7a058d57927e621a2512",
}
MINUTE = 60_000
LOCKED = (
    "t", "train_cut", "train_last", "baseline_train_last", "feature_end",
    "baseline_feature_end", "decision", "baseline_decision", "side", "baseline_side",
)
OBSERVED = (
    "t", "arm", "delay", "entry_at", "exit_at", "entry", "exit",
    "funding", "hit", "net14", "net30",
)
# LC03 lags start at t. The Y decision waits a minute. The baseline is X,
# not LC03's separate model called B or its later X executions.
ARMS = {
    ("Y", 3): ("A", 2), ("Y", 6): ("A", 5),
    ("X", 2): ("B", 2), ("X", 5): ("B", 5),
}
SIDES = {"0": "all", "1": "long", "-1": "short"}


def read_sources(root):
    # Parse exactly the verified bytes, including the original line endings.
    data = {}
    for name, digest in SHA256.items():
        raw = (root / name).read_bytes()
        if hashlib.sha256(raw).hexdigest() != digest:
            raise ValueError(f"SHA256 mismatch for {name} at LC03 {REVISION}")
        data[name] = raw
    return {name: csv.DictReader(io.StringIO(raw.decode("utf-8"), newline=""))
            for name, raw in data.items()}


def locked_rows(sources):
    fit = {(r["block"], r["trend"]): r for r in sources["out/fit.csv"]}
    baseline = {r["block"]: r["last_train"]
                for r in sources["../lead-side/out/fit.csv"] if r["model"] == "X"}
    for r in sources["out/calls.csv"]:
        t = int(r["t"])
        a = fit[r["block"], r["trend"]]
        yield (t, a["cut"], a["last"], baseline[r["block"]], t + MINUTE,
               t, t + MINUTE, t, r["Y"], r["X"])


def selected(rows):
    for r in rows:
        lag = int(r["lag"])
        pair = ARMS.get((r["model"], lag))
        if pair is not None:
            yield r, lag, *pair


def observed_rows(sources):
    for r, lag, arm, delay in selected(sources["out/paths.csv"]):
        t = int(r["t"])
        entry_at = t + lag * MINUTE + int(r["entry_ms"])
        exit_at = t + (lag + 30) * MINUTE + int(r["exit_ms"])
        yield (t, arm, delay, entry_at, exit_at, r["entry"], r["exit"],
               r["funding"], r["hit"], r["net14"], r["net30"])


def expected_groups(sources):
    groups = {}
    for r, _, arm, delay in selected(sources["out/summary.csv"]):
        key = f"{arm}/{delay}/{SIDES[r['side']]}"
        groups[key] = {
            "n": int(r["n"]), "hits": int(r["hits"]),
            "net14": float(r["net14"]), "net30": float(r["net30"]),
        }
    return groups


def write_csv(path, header, rows):
    with path.open("x", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream, lineterminator="\n")
        writer.writerow(header)
        writer.writerows(rows)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("lc_dir", type=Path, metavar="LC_DIR", help="LC03 lead-response directory")
    parser.add_argument("new_dir", type=Path, metavar="NEW_DIR", help="new output directory")
    args = parser.parse_args()
    out = args.new_dir
    try:
        if out.exists():
            parser.error(f"refusing to overwrite {out}")
        sources = read_sources(args.lc_dir)
        out.mkdir()
        write_csv(out / "locked.csv", LOCKED, locked_rows(sources))
        write_csv(out / "observed.csv", OBSERVED, observed_rows(sources))
        with (out / "expected.json").open("x", encoding="utf-8", newline="") as stream:
            json.dump(expected_groups(sources), stream, indent=2, sort_keys=True, allow_nan=False)
            stream.write("\n")
    except (OSError, ValueError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
