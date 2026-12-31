"""LC05 uses the unchanged LC04 input contract. Source fingerprints from RF01, BTCUSDT only."""
from pathlib import Path
import hashlib

import numpy as np
import pandas as pd

M = 60_000
DAY = 1440*M
EPOCH = 1638316800000  # start of minute tapes, 2021-12-01 UTC
CUT = np.array([t.value // 1_000_000 for t in
                pd.date_range("2023-12-01", "2026-12-01", freq="3MS", tz="UTC")])
FIRST = "index_gap/rank-market/first.npz"
FUND = "onset_clock/settlements.csv"
WAVES = "premium/market/waves.csv.gz"
SHA = {
    "perp.npy": "4d377a1a0f8f8ae09cd4c144b419ad7413f9542fdbc63d942d1a5c46ff542d35",
    "spot.npy": "a87f33dd432a12e550c2739701998c62538a8256a3bc747127d7338b83dd0608",
    FIRST: "c81bcad34e5e2f091786015a864c15d7b5ecdc1c4c798f00f804600fe103b520",
    FUND: "dd04e9310ef431e6487224628ad6ba4d8fa902b47357dae689378abd0935c25b",
    WAVES: "1f07fcab75be048e239158d54891fa56e0f2a2e63af33b1d4c5ecd0d17c5178d",
}


def check(ok, error):
    if not ok:
        raise ValueError(error)


def source(folder, name):
    path = Path(folder) / name
    with path.open("rb") as f:
        check(hashlib.file_digest(f, "sha256").hexdigest() == SHA[name], name)
    return path


def bars(folder, market):
    raw = np.load(source(folder, market+".npy"), mmap_mode="r", allow_pickle=False)
    check(raw.shape == ((CUT[-1]-EPOCH)//M, 7) and raw.dtype == np.int64, market)
    return raw


def quotes(arc, perp):
    tape = perp[(CUT[0]-EPOCH)//M:]
    with np.load(source(arc, FIRST), allow_pickle=False) as data:
        x, ms, n, flag = (data[k].astype(np.int64) for k in ("price", "delay", "count", "suspect"))
    bad = (flag != 0) | (tape[:, 4] <= 0)
    valid = ~bad & (n > 0) & (ms >= 0) & (ms < 10_000) & (x == tape[:, 0]) & (x > 0)
    return np.where(valid, x, 0), ms, bad


def save(frame, dest, name):
    frame.to_csv(dest / (name+".csv"), mode="x", index=False, lineterminator="\n")
