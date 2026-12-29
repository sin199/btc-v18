"""Time in this study is decision time. All stored timestamps are UTC milliseconds."""
from hashlib import file_digest
from pathlib import Path
import json

import numpy as np
import pandas as pd

from .history import M, START, END, SIZE, HERE, check, digest, write_json

DAY = 1440*M
ROOT = HERE.parent
OLD = ROOT/"index_gap"
PRIMARY = 1701388800000
RECENT = 1780272000000
CUTS = [int(x.timestamp())*1000 for x in pd.date_range("2023-12-01", "2026-12-01", freq="6MS", tz="UTC")]
AGES = (5, 15, 10085)
WINDOWS = {"primary": (PRIMARY, RECENT), "recent": (RECENT, END)}
CALENDARS = ("P", "J")
TIMES = (2, 5)
SIDES = {"all": 0, "long": 1, "short": -1}
BASELINES = ("B", "fade", "trend", "buy", "sell", "net", "opposite")
MODELS = ("X", *BASELINES, "O")


def filehash(path):
    with path.open("rb") as f:
        return file_digest(f, "sha256").hexdigest()


def verify(*names):
    for group in names:
        manifest = HERE/(group + ".sha256")
        for line in manifest.read_text().splitlines():
            h, x = line.split("  ", 1)
            path = (HERE/x).resolve()
            check(path.is_relative_to(ROOT) and filehash(path) == h, ("digest", path))


def save(data, path):
    zipargs = dict(method="gzip", mtime=0, compresslevel=6) if path.suffix == ".gz" else None
    data.to_csv(path, mode="x", compression=zipargs, index=False, float_format="%.15g",
                lineterminator="\n")


def perp(inputs):
    source = json.loads((ROOT/"onset_clock/months.json").read_text())
    path = inputs/"perp.npy"
    check(filehash(path) == source["hashes"]["perp.npy"], "perpetual minute data")
    arr = np.load(path, allow_pickle=False, mmap_mode="r")
    check(arr.shape == (SIZE, 7) and arr.dtype == np.dtype("<i8"), "perp layout")
    return arr


def positions(source):
    meta = json.loads((HERE/"sources/summary.json").read_text())
    check((source/"pages.csv").read_bytes() == (HERE/"sources/pages.csv").read_bytes(), "page pins")
    data = np.load(source/"positions.npy", allow_pickle=False, mmap_mode="r")
    check(data.shape == (SIZE, 2) and data.dtype == np.dtype("<i8") and
          digest(data.tobytes()) == meta["grid"], "margin snapshots")
    return data


def old_calendar():
    p = pd.read_csv(OLD/"chronology-lock/decisions.csv")
    p = p[(p.arm == "P") & (p.kept == 1)].copy()
    p["d"] = p.t+M
    check(len(p) == 1701 and p.d.diff().dropna().ge(60*M).all(), "frozen P60")
    for w, (first, stop) in WINDOWS.items():
        take = p[p.window == w].d
        check(take.min() >= first and take.max()+36*M <= stop, "complete reference window")
    return p[["d", "side"]].rename(columns={"side": "O"}).reset_index(drop=True)
