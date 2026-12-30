"""Verify the sparse-tape corrections independently from the recorded candidate minute."""
from hashlib import sha256
from pathlib import Path
import sys

import numpy as np
import pandas as pd

from .audit_source import HERE, ROOT, S, M, require, write
from .audit_market import A, agree
from .prints import read


def earliest(v, base):
    for ident, t, price in v.tolist():
        if abs(price-base)*500 >= base:
            return ident, t, price, (1 if price > base else -1)
    raise ValueError("no crossing")


def check_daily(tapes):
    archived = pd.read_csv(ROOT/"index_gap/rank-days.csv").set_index("date")
    days = pd.read_csv(HERE/"source/days.csv").set_index("date")
    require(days.index.is_unique, "one entry per day")
    raw = pd.read_csv(HERE/"source/minutes.csv")
    book = pd.read_csv(HERE/"paths/bins.csv")
    require(set(tapes) == set(raw.start) == set(book.start), "raw subset")
    original = pd.read_csv(HERE/"lock/calls.csv")
    sample = original[original.clock == "Q"].groupby("month").d.min().to_numpy()+2*M
    require(np.array_equal(sorted(sample), raw.loc[raw.tasks.str.contains("monthly"), "start"]),
            "one fast print per issue month")
    for day, group in raw.groupby("day"):
        expected, item = archived.loc[day], days.loc[day]
        require(all(expected[k] == item[k] for k in ["sha256", "bytes", "records", "verified"]),
                ("archive", day))
        disk = np.concatenate([tapes[k] for k in group.start])
        require(len(disk) == item.selected and len(group) == item.slots and
                sha256(disk.tobytes()).hexdigest() == item.digest, "archive sample")
        for r in group.itertuples(index=False):
            v = tapes[r.start]
            require((v[:, 1]//M*M == r.start).all() and (np.diff(v[:, 0]) > 0).all() and
                    (np.diff(v[:, 1]) >= 0).all(), "ordered tape")
            require((r.count, r.first_id, r.last_id, r.first_ms, r.last_ms, r.open, r.high, r.low, r.close) ==
                    (len(v), v[0, 0], v[-1, 0], v[0, 1], v[-1, 1], v[0, 2], v[:, 2].max(), v[:, 2].min(),
                     v[-1, 2]), "recorded range")
    return dict(archives=len(days), bytes=int(days.bytes.sum()), daily_records=int(days.records.sum()),
                months=len(sample), minutes=len(tapes), checks=int(raw["count"].sum()))


def run(folder, cache, dest):
    p = np.load(folder/"perp.npy", mmap_mode="r", allow_pickle=False)
    with np.load(ROOT/"index_gap/rank-market/first.npz", allow_pickle=False) as z:
        bad = z["suspect"]
    tapes = read(cache)
    report = check_daily(tapes)
    compact = pd.read_csv(HERE/"exact/times.csv.gz")
    orig = pd.read_csv(HERE/"results/joined.csv.gz")
    subset = orig[(orig.clock != "Old") & orig.minutes.isin([2, 5])]
    require(not compact.duplicated(["clock", "d", "minutes"]).any(), "path uniqueness")
    require(np.array_equal(compact[["clock", "d", "minutes", "First", "actual"]],
                           subset[["clock", "d", "minutes", "First", "actual"]]), "all clocks")
    ties = wave_checks = 0
    for row in compact.itertuples(index=False):
        r = row.received
        price = int(row.entry)
        high = (price*501+499)//500
        low = price*499//500
        require(row.before == row.before_exact, "no unsupported pre-entry corrections")
        initial, sign = -1, 0
        identifier = ms = cents = 0
        for k in range(30):
            t = r+k*M
            bar = p[(t-S)//M]
            if t in tapes:
                z = tapes[t][:, 2]
                up, down = np.max(z) >= high, np.min(z) <= low
            else:
                require(not bad[(t-A)//M], "minute not reconstructed")
                up, down = bar[1] >= high, bar[2] <= low
            if up or down:
                initial = k
                if k == 5 or up == down:
                    identifier, ms, cents, sign = earliest(tapes[t], price)
                    ties += int(up == down)
                else:
                    sign = 1 if up else -1
                break
        require((initial, sign, identifier, ms, cents) ==
                (row.first_exact, row.side_exact, row.first_id, row.first_ms, row.first_cents), "print identity")
        timely = ((ms or r+initial*M)-row.entry_ms >= 300000) and row.before < 0
        strict = timely and row.First == sign == row.actual
        require((row.timely, row.strict_exact, row.first_right, row.enrolled, row.sustained_exact) ==
                (timely, strict, sign == row.First, initial >= 0, timely and sign == row.actual),
                ("strict onset", row.d))
        event = row.wave_start
        if event-r in [300000, 1800000]:
            wave_checks += 1
            base = int(p[(row.anchor_start-S)//M, 0])
            identity, event, cents, direction = earliest(tapes[event], base)
            require((row.wave_id, row.wave_ms, row.wave_cents, row.side_start) ==
                    (identity, event, cents, direction), "wave order")
        else:
            require((row.wave_id, row.wave_ms, row.wave_cents) == (0, 0, 0), "wave interior")
        linked = 300000 <= event-row.entry_ms <= 1800000
        require((row.valid_wave, row.covered, row.opposite, row.correct_by_anchor) ==
                (linked, linked and row.side_start == row.First, linked and row.side_start != row.First,
                 linked and row.side_start == row.First and row.entry_ms <= row.anchor_start), "alignment")
    total = pd.read_csv(HERE/"exact/summary.csv")
    for q in total.itertuples():
        c = compact[(compact.clock == q.clock) & (compact.window == q.window) & (compact.minutes == q.minutes)]
        if q.side != "all":
            c = c[c.First == (1 if q.side == "long" else -1)]
        require(len(c) == q.n and agree(c.first_right.sum()/c.enrolled.sum(), q.first_rate),
                "first-hit denominator")
        for k in ("enrolled", "first_right", "timely", "early_right", "sustained_exact", "strict_exact",
                  "valid_wave", "covered", "opposite", "by_anchor", "correct_by_anchor"):
            require(c[k].sum() == getattr(q, k), k)
    report.update(paths=len(compact), dual_touch=ties, wave_edges=wave_checks, errors=0)
    write(dest, report)


if __name__ == "__main__":
    run(*map(Path, sys.argv[1:]))
