"""Every integer millisecond between two and five minutes. No post-hoc choice of alert times."""
from pathlib import Path
import sys
import numpy as np
import pandas as pd
from receipt_path.path import L, H, breakpoints, lookup, read_tapes
from margin_clock.common import check, save
from .forecast import ROOT, verify
from .grade import CALENDARS, RULES, RANGES, load

TICKS = H-L+1
WINDOW = list(RANGES)


def rebuild(c):
    with np.load(ROOT/"receipt_path/market/after.npz", allow_pickle=False) as data:
        check(np.array_equal(data["d"], c.d), "calendar")
        entries, ends = [read_tapes(data, v) for v in ("entry", "end")]
    # Change in number of correct predictions at each tick, by issue side.
    shape = (len(WINDOW), len(CALENDARS), len(RULES), 2)
    diff = np.zeros((*shape, TICKS), dtype=np.int16)
    n = np.zeros(shape, dtype=np.int32)
    detail = []
    for row, a, b in zip(c.itertuples(index=False), entries, ends, strict=True):
        possible = np.unique(np.r_[L, breakpoints(a[0]), breakpoints(b[0]), H+1])
        bounds = possible[(L <= possible) & (possible <= H+1)]
        lag = bounds[:-1]
        dt = np.diff(bounds)
        pa, pb = (lookup(*event, lag)[1] for event in (a, b))
        ok = (pa != 0) & (pb != 0)
        actual = np.where(ok, np.sign(pb-pa), 0)
        w = WINDOW.index(row.window)
        signs = [getattr(row, r) for r in RULES]
        calendars = [i for i, name in enumerate(CALENDARS) if getattr(row, name)]
        for side in (1, -1):
            change = np.diff((actual == side).astype(np.int16), prepend=np.int16(0))
            at = np.flatnonzero(change)
            for calendar in calendars:
                for j in np.flatnonzero(np.array(signs) == side):
                    diff[w, calendar, j, int(side < 0), lag[at]-L] += change[at]
                    n[w, calendar, j, int(side < 0)] += 1
        good = int(dt[actual == 1].sum())
        bad = int(dt[actual == -1].sum())
        right = lambda s: good if s == 1 else (bad if s == -1 else 0)
        detail.append(dict(d=row.d, up_ms=good, down_ms=bad, flat_ms=int(dt[ok & (actual == 0)].sum()),
                           missing_ms=int(dt[~ok].sum()), start=actual[0], finish=actual[-1],
                           X_ms=right(row.X), USD_ms=right(row.USD), Raw_ms=right(row.Raw)))
    hits = diff.cumsum(axis=-1, dtype=np.int16)
    check(((0 <= hits) & (hits <= n[..., None])).all(), "counts")
    results = pd.DataFrame(detail)
    prev = pd.read_csv(ROOT/"receipt_path/sweep/paths.csv")
    check(results.d.equals(prev.d) and results.X_ms.equals(prev.right_ms) and
          results.missing_ms.equals(prev.unpriced_ms) and results.flat_ms.equals(prev.flat_ms), "old tape")
    return hits, n, results


def pressure(c, hits, n):
    records = []
    for w, label in enumerate(WINDOW):
        for i, calendar in enumerate(CALENDARS):
            old = hits[w, i, RULES.index("X")].sum(axis=0)
            initial = int(((c.window == label) & c[calendar].eq(1)).sum())
            for k, name in enumerate(RULES):
                both = hits[w, i, k]
                total = both.sum(axis=0)
                change = total-old
                enough = n[w, i, k].sum() >= 20*len(RANGES[label])
                side_ok = ((10*both >= 7*n[w, i, k, :, None]) & (n[w, i, k, :, None] > 0)).all(axis=0)
                record = dict(window=label, calendar=calendar, rule=name, n=initial,
                              issued=int(n[w, i, k].sum()), long=int(n[w, i, k, 0]), short=int(n[w, i, k, 1]),
                              worst=total.min(), best=total.max(), first=total[0], last=total[-1],
                              min_change=change.min(), max_change=change.max(),
                              better_ms=int((change > 0).sum()), equal_ms=int((change == 0).sum()),
                              worse_ms=int((change < 0).sum()), target_ms=int(
                                  (enough & side_ok & (10*total >= 7*initial)).sum()))
                records.append(record)
    return pd.DataFrame(records)


def recap(calls, detail):
    table = calls.merge(detail, on="d", validate="one_to_one")
    groups = []
    for window in WINDOW:
        for cal in CALENDARS:
            segment = table[(table.window == window) & (table[cal] == 1)]
            for key, mask in (("all", segment.X != 0), ("X_long", segment.X == 1),
                              ("X_short", segment.X == -1), ("agree_short", segment.X.eq(-1) & segment.B.eq(-1)),
                              ("agree_long", segment.X.eq(1) & segment.B.eq(1))):
                v = segment[mask]
                was_bad = np.where(v.X > 0, v.down_ms, v.up_ms) == TICKS
                was_good = v.X_ms == TICKS
                changed = v.X != v.USD
                first = (v.USD == v.start) & (v.USD != 0)
                last = (v.USD == v.finish) & (v.USD != 0)
                groups.append(dict(window=window, calendar=cal, group=key, n=len(v), changed=changed.sum(),
                                   both=(first & last).sum(), neither=(~first & ~last).sum(),
                                   both_X=((v.X == v.start) & (v.X == v.finish)).sum(),
                                   continuous_X=was_good.sum(), always_wrong_X=was_bad.sum(),
                                   unanimous_wrong=(was_bad & (v.B == v.X)).sum(),
                                   rescued=((v.USD_ms == TICKS) & was_bad).sum(),
                                   rescued_unanimous=((v.USD_ms == TICKS) & was_bad & (v.B == v.X)).sum(),
                                   ruined=((v.USD_ms == 0) & was_good).sum(),
                                   continuous=(v.USD_ms == TICKS).sum(),
                                   no_success=(v.USD_ms == 0).sum()))
    return table, pd.DataFrame(groups)


def run(dest):
    verify("BEFORE", "SOURCE", "LOCK", "GRADING")
    c, endpoint = load()
    counts, n, raw = rebuild(c)
    for m, k in ((2, "start"), (5, "finish")):
        piece = endpoint[endpoint.minutes.eq(m)]
        check(piece.d.reset_index(drop=True).equals(raw.d) and np.array_equal(piece.actual, raw[k]), "end")
    table, stats = recap(c, raw)
    dest.mkdir()
    save(table, dest/"paths.csv.gz")
    save(stats, dest/"persistent.csv")
    save(pressure(c, counts, n), dest/"uniform.csv")
    np.savez_compressed(dest/"totals.npz", counts=counts, alerts=n, rules=RULES, windows=WINDOW,
                        calendars=CALENDARS, sides=["long", "short"], low=L, high=H)
    print("decision/lag pairs", len(raw)*TICKS)


if __name__ == "__main__":
    run(Path(sys.argv[1]))
