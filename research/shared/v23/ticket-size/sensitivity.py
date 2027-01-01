"""Training-only count discrepancy stress. No test observations are removed or repriced."""
from pathlib import Path
import sys

import numpy as np
import pandas as pd

from data import CUT, DAY, M, EPOCH, FIRST, bars, quotes, source, check, save
from events import pool
from predict import EXTRA, FULL, ticket, frozen, forecast, target
from score import locked


def identify(t, bad):
    i = (t-CUT[0])//M
    check(i.min() >= 65 and i.max() <= len(bad), "audit bounds")
    lo, hi = (np.searchsorted(np.flatnonzero(bad), x) for x in (i-65, i))
    return hi > lo


def main(folder, arc, out, dest):
    prior = locked(out)
    perp, spot = bars(folder, "perp"), bars(folder, "spot")
    q, times = frozen(pool(perp, spot)[0])
    prices = quotes(arc, perp)[0]
    i = (q.t.to_numpy()-EPOCH)//M
    q[EXTRA] = np.column_stack([ticket(data, i) for data in (perp, spot)])
    q["complete"] = np.isfinite(q[FULL].to_numpy()).all(axis=1)
    original, fits = forecast(q, times, prices)
    pd.testing.assert_frame_equal(prior, original, check_exact=True)
    pd.testing.assert_frame_equal(pd.read_csv(out/"fit.csv", float_precision="round_trip"),
                                  fits, check_exact=True)
    with np.load(source(arc, FIRST), allow_pickle=False) as data:
        archive = data["count"].astype(np.int64)
    raw = perp[(CUT[0]-EPOCH)//M:, 6]
    mask = identify(q.t.to_numpy(), archive != raw)
    check(not times.t.isin(q.t[mask]).any(), "issue affected")
    details = []
    for row in q[mask].itertuples():
        end = (row.t-CUT[0])//M
        idx = np.arange(end-65, end)
        bad = idx[raw[idx] != archive[idx]]
        blocks = [k for k in range(6, 12) if CUT[k-2] <= row.t < CUT[k]-7*DAY]
        effective = [k for k in blocks if row.complete and np.isfinite(target(
            np.array([row.t]), row.original, prices, CUT[k])[0])]
        details.append(dict(t=row.t, original=row.original, differing=len(bad),
                            first=CUT[0]+M*bad.min(), last=CUT[0]+M*bad.max(),
                            kline_count=raw[bad].sum(), archive_count=archive[bad].sum(),
                            training_blocks="|".join(map(str, effective))))
    # The input to forecast is all training candidates, plus all issued rows.
    clean, revised = forecast(q.loc[~mask].copy(), times, prices)
    check(len(clean) == len(prior) and clean.t.equals(prior.t), "reduced test set")
    details_by_arm = []
    for name in ("P", "N"):
        score = name.lower()+"_score"
        delta = (prior[score]-clean[score]).abs()
        details_by_arm.append(dict(model=name, n=len(prior),
                                   removed=int((fits.n-revised.n)[fits.model == name].sum()),
                                   max_abs=delta.max(), changed_scores=(delta > 0).sum(),
                                   changed_sides=(prior[name] != clean[name]).sum()))
    dest.mkdir()
    save(pd.DataFrame(details), dest, "windows")
    save(pd.DataFrame(details_by_arm), dest, "changes")
    save(clean["t p_score n_score P N J R".split()], dest, "calls")


if __name__ == "__main__":
    main(*map(Path, sys.argv[1:]))
