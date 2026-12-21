"""Recheck exported aggregates and matching from raw bars without audit.outcomes."""
from pathlib import Path
import sys
import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "v15-entry-audit"))
from signals import D, START, STEP, ORIGIN, inputs, VERS


def close(x, y):
    np.testing.assert_allclose(x, y, rtol=0, atol=2.1e-6)


def check_matching(venue, rows):
    _, _, tape, _, funding = inputs(90, venue)
    grid = pd.read_csv(VERS / "results/decisions.csv.gz")
    grid = grid[grid.venue == venue]
    w = pd.read_csv(HERE.parent / "w09-diagnosis/results/calls.csv.gz")
    onset = w[(w.venue == venue) & (w.period == "main") & (w.policy == "Archive")]
    i = grid.i.to_numpy()
    np.testing.assert_array_equal(i, np.arange(START, len(tape)-12))
    windows = np.lib.stride_tricks.sliding_window_view(tape[:, 4], 13)
    var = np.r_[np.zeros(12), (np.diff(np.log(windows), axis=1)**2).sum(axis=1)]
    groups = []
    for day in np.unique(i//D):
        start = day*D
        edges = np.percentile(var[start-28*D:start], [20, 40, 60, 80])
        groups.extend(np.digitize(var[start:start+D], edges, right=True))
    cells = i//48*5 + np.asarray(groups[:len(i)])
    for minutes in (30, 60):
        entry, exit_px = tape[i+2, 1], tape[i+minutes//5, 4]
        f = np.zeros_like(entry)
        for t, row in funding.iterrows():
            mask = ((ORIGIN+(i+2)*STEP < t) & (t <= ORIGIN+(i+1+minutes//5)*STEP))
            if mask.any():
                mark = row.mark if np.isfinite(row.mark) else tape[(t-ORIGIN)//STEP-1, -1]
                f[mask] += row.rate*mark
        long = exit_px*.9998*.9995 - entry*1.0002*1.0005 - f
        short = entry*.9998*.9995 - exit_px*1.0002*1.0005 + f
        room = np.maximum(long, short) > 0
        for row in rows[rows.minutes == minutes].itertuples():
            chosen = np.isin(i, onset.i) if row.model == "V19" else grid[row.model].to_numpy() != 0
            n = np.bincount(cells)
            avg = np.bincount(cells, weights=room)[cells[chosen]]/n[cells[chosen]]
            assert row.sent == chosen.sum() and row.isolated == (n[cells[chosen]] == 1).sum()
            close(row.room_pct, 100*room[chosen].mean())
            close(row.matched_pct, 100*avg.mean())
            close(row.vs_matched_pp, 100*(room[chosen]-avg).mean())


if __name__ == "__main__":
    s, r, t = (pd.read_csv(HERE / f"{f}.csv") for f in ("summary", "review", "timing"))
    assert (len(s), len(r), len(t)) == (130, 4, 12)
    assert (s.sent == s.win+s.opposite+s.neither).all()
    close(s.net_bp, s.gross_bp-s.cost_bp+s.funding_bp)
    close(r.count_delta_bp+r.selection_delta_bp, r.filter_delta_bp)
    close(r.kept_per_seed_bp, r.kept_per_call_bp*(1-r.dropped/r.paired))
    close(r.random_keep_bp, r.delayed_bp*(1-r.dropped/r.paired))
    for venue in ("bn", "okx"):
        check_matching(venue, t[t.venue == venue])
    print("Checked partitions, fee and review identities, and all 12 timing comparisons.")
