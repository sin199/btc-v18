"""Pair the already locked predictions with the preserved BTCUSDT public price paths."""
from pathlib import Path

import numpy as np
import pandas as pd

from .common import A, C, D, M, Q, ROOT, ensure
from .model import PREDICTIONS

PRIMARY_START = 1701388800000
KEY = ["clock", "d", "minutes"]


def prices():
    paths = pd.read_csv(Q/"paths/prices.csv.gz", float_precision="round_trip")
    paths = paths.loc[paths.clock.isin(["P", "Q"]) & (paths.d >= A) & (paths.d < D)].copy()
    exact = pd.read_csv(Q/"exact/times.csv.gz")
    exact = exact[(exact.d >= A) & (exact.d < D)].copy()
    raw = paths[paths.minutes.isin([2, 5])].set_index(KEY).sort_index()
    tape = exact.set_index(KEY).sort_index()
    for name in ("received", "entry_ms", "end_ms", "entry", "end", "actual", "wave_start", "side_start"):
        ensure(tape[name].equals(raw[name]), ("cross-ledger", name))
    raw = raw.assign(side=tape.side_exact, first_min=tape.first_exact, pre=tape.before_exact,
                     full_five=tape.full5, valid=tape.valid_wave, by=tape.by_anchor)
    alt = paths[paths.minutes.isin([7, 10])].set_index(KEY)
    ensure(alt[["post_bad", "pre_bad", "flags"]].eq(0).all().all() and
           alt.state.isin(["untouched", "single"]).all(), "minute stress requires clean states")
    alt = alt.assign(side=alt.touch_side, first_min=alt["first"], pre=alt.before,
                     full_five=alt["first"].ge(5).astype(int), valid=alt.wave_start.gt(0).astype(int),
                     by=(alt.wave_start.gt(0) & alt.received.le(alt.anchor_start)).astype(int))
    tbl = pd.concat([raw, alt], axis=0).sort_index().reset_index()
    ensure(not tbl.duplicated(KEY).any() and len(tbl) == 921*4 and
           (tbl.received == tbl.d+tbl.minutes*M).all(), "receipt alignment")
    ensure(tbl["entry"].gt(0).all() and tbl.end.gt(0).all() and tbl.move.notna().all() and
           (tbl.entry_ms-tbl.received).between(0, 9999).all() and
           (tbl.end_ms-tbl.received-30*M).between(0, 9999).all(), "print gaps")
    ensure((tbl.side.ne(0) == tbl.first_min.ge(0)).all() and
           (tbl["by"] <= tbl.valid).all(), "unresolved prior labels")
    ensure(((tbl.d < C) == (tbl.window == "primary")).all(), "test split")
    tbl["ready"] = (tbl.pre.lt(0) & tbl.full_five.eq(1)).astype(int)
    tbl["reversal"] = (tbl.side*tbl.actual < 0).astype(int)
    tbl["expense"] = tbl.fee
    with np.load(ROOT/"index_gap/rank-market/first.npz", allow_pickle=False) as data:
        price, delay, count, flag = [data[k] for k in ("price", "delay", "count", "suspect")]
        for delta in (1, 5, 15):
            i = ((tbl.received-PRIMARY_START)//M+delta).to_numpy()
            ok = (delay[i] < 10000) & (count[i] > 0) & (price[i] > 0)
            tbl[f"mark_{delta}"] = np.where(ok, price[i], 0)
            tbl[f"dir_{delta}"] = np.where(ok, np.sign(price[i].astype("int64")-tbl.entry.to_numpy()), 0)
            tbl[f"flag_{delta}"] = flag[i].astype(int)
    selected = KEY + ("month window received entry_ms entry end_ms end pre first_min side full_five ready "
                      "actual reversal move expense turns event wave_start side_start anchor_start valid by "
                      "mark_1 dir_1 flag_1 mark_5 dir_5 flag_5 mark_15 dir_15 flag_15").split()
    return tbl[selected]


def joined(lock: Path):
    signals = pd.read_csv(lock/"predictions.csv")
    ensure(not signals.duplicated(["d", "clock"]).any() and
           signals[list(PREDICTIONS)].isin([-1, 0, 1]).all().all(), "invalid lock")
    columns = ["clock", "d", "window", "month", *PREDICTIONS]
    panel = prices().merge(signals[columns], on=["clock", "d", "window", "month"],
                           validate="m:1", how="left")
    ensure(not panel.isna().any().any() and (panel.d == panel.received-panel.minutes*M).all(), "key loss")
    for _, events in panel.loc[panel.valid == 1].groupby(["clock", "minutes"]):
        ensure(events.wave_start.is_unique, "one-to-one event match")
    return panel
