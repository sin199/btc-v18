"""Cross-check the published MAP-01 tables using reference events and sparse matching."""
import io
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.sparse import csr_matrix
from scipy.sparse.csgraph import maximum_bipartite_matching

from audit import LAB, SHARED, W09, V22, Sources

ROOT = Path(__file__).resolve().parent / "results"


def check(row, **expected):
    for field, value in expected.items():
        np.testing.assert_allclose(row[field], value, rtol=0, atol=1e-7, err_msg=field)


def check_prices(row, b, i, s):
    x, y = b[i+2, 1], b[i+12, 4]
    ratio = y/x
    raw = 10000*s*(ratio-1)
    # Expand the two fill prices and fee terms algebraically.
    net = raw - 7*(1+ratio) + s*.001*(ratio-1)
    check(row, n=len(i), correct_close=(s*(y-b[i, 4]) > 0).sum(),
          correct_delayed=(raw > 0).sum(), net_wins=(net > 0).sum(),
          right_but_nonpositive=((raw > 0) & (net <= 0)).sum(),
          gross_bp=raw.mean(), net_bp=net.mean())
    return abs(raw)


def verify():
    data = Sources()
    calls = pd.read_csv(io.BytesIO(data.read(LAB, "research/ref/alerts.csv")))
    events = pd.read_csv(io.BytesIO(data.read(LAB, "research/ref/events.csv")))
    clean = pd.read_csv(io.BytesIO(data.read(SHARED, W09+"calls.csv.gz")))
    signals = pd.read_csv(ROOT/"signals.csv").set_index(["venue", "model", "side"])
    timing = pd.read_csv(ROOT/"timing.csv").set_index(["venue", "model"])
    periods = pd.read_csv(ROOT/"periods.csv").set_index(["venue", "model", "period"])
    d1 = pd.read_csv(ROOT/"direction.csv").set_index(["venue", "times"])
    np.testing.assert_equal([len(t) for t in (signals, timing, periods, d1)], [24, 8, 24, 4])
    for k, path in [("bn", "binance"), ("okx", "okx")]:
        b = np.frombuffer(data.read(LAB, f"research/{path}.bin"), "<f8").reshape(105120, -1)
        ev = events.query('k == @k and method == "R15"').sort_values("e")
        e, f, side = [ev[c].to_numpy()[:, None] for c in ["e", "first", "d"]]
        z = clean.query('venue == @k and policy == "Clean" and period == "main"')
        for name in ("Price", "Neutral", "R15", "Clean"):
            rows = z.rename(columns={"side": "s"}) if name == "Clean" else calls.query(
                "k == @k and method == @name")
            i, s = rows.i.to_numpy(), rows.s.to_numpy()
            end = b[e, 4]
            eligible = ((i < f) & (e-i >= 2) & (e-i <= 12)
                        & (side*(end/b[i, 4]-1) >= .0075-1e-12)
                        & (side*(end/b[i+2, 1]-1) >= .005-1e-12))
            early = (f-i >= 3)
            counts = []
            for mask in (eligible, eligible & early):
                matches = maximum_bipartite_matching(csr_matrix(mask), perm_type="column")
                counts.append((matches >= 0).sum())
            hit = rows.hit.to_numpy(bool)
            # Same-sign first shocks are >12 bars apart, so they cannot reuse an alert.
            first = (eligible & (side == s)).argmax(axis=1)
            matched = (eligible & (side == s)).any(axis=1)
            chosen = first[matched]
            np.testing.assert_array_equal(np.sort(chosen), np.flatnonzero(hit))
            ahead = np.zeros(len(i), bool)
            ahead[chosen] = early[matched, chosen]
            check(timing.loc[k, name], hits=hit.sum(), events=len(e), ceiling=counts[0],
                  outside=len(e)-counts[0], early=ahead.sum(), early_ceiling=counts[1])
            for direction in (-1, 0, 1):
                sel = (s == direction) | (direction == 0)
                row = signals.loc[k, name, direction]
                check_prices(row, b, i[sel], s[sel])
                check(row, events=len(e) if not direction else (side == direction).sum(),
                      hits=hit[sel].sum(), early=ahead[sel].sum())
            for p in (1, 2, 3):
                sel = (i//288-275)//30 == p-1
                row = periods.loc[k, name, p]
                check_prices(row, b, i[sel], s[sel])
                check(row, hits_by_alert_day=hit[sel].sum())
        all_d = pd.read_csv(io.BytesIO(data.read(SHARED, V22+f"{k}-D1.csv.gz"))).set_index("i")
        grid = np.arange(79200, 105108)
        for name, ix in [("alert", z.i.to_numpy()), ("other", np.setdiff1d(grid, z.i))]:
            row = d1.loc[k, name]
            signs = all_d.loc[ix, "side"].to_numpy()
            raw = check_prices(row, b, ix, signs)
            check(row, abs_mean_bp=raw.mean(), abs_median_bp=np.median(raw),
                  abs_ge50=(raw >= 50-1e-8).sum())
            if name == "alert":
                check(row, disagree_with_alert=(signs != z.side.to_numpy()).sum())
    print("Verified 24 side rows, 8 timing bounds, 24 period rows and 4 D1 groups.")


if __name__ == "__main__":
    verify()
