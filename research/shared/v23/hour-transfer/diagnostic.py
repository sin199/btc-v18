"""Post-result checks. No estimates from this module are used for prediction."""
from pathlib import Path
import sys

import numpy as np
import pandas as pd

from data import bars, quotes, source, save, check, M, CUT, EPOCH, FIRST
from transfer import verify, HERE, read

PREVIOUS = dict(S60=None, S30="S60", C30="S30", F0="C30",
                B2="F0", F2="B2", B5="F0", F5="B5")


def market_checks(tape, arc, obs):
    with np.load(source(arc, FIRST), allow_pickle=False) as f:
        count = f["count"]
        flagged = f["suspect"] != 0
    diff = (tape[(CUT[0]-EPOCH)//M:, 6] != count)
    valid = (obs.entry > 0) & (obs.exit > 0)
    a = (obs.t.to_numpy()-CUT[0])//M + obs.lag.to_numpy()
    affected = diff[a] | diff[a+30]
    test = ((CUT[4]-CUT[0])//M)
    check(flagged[test:][diff[test:]].all() and not (affected & valid).any(), "suspect endpoint")
    return pd.DataFrame([dict(mismatched=diff[test:].sum(), flagged=(diff & flagged)[test:].sum(),
                              paths=len(obs), endpoints_affected=affected.sum(),
                              affected_used=(affected & valid).sum(), missing=(~valid).sum())])


def outcomes(t, spot, perp, price):
    # Require positive volume at close samples. Quote filters follow LC10.
    def close(tape, offset):
        i = (t-EPOCH)//M - 1 + offset
        return np.where(tape[i, 4] > 0, tape[i, 3], 0)

    a = (t-CUT[0])//M
    paths = {"S60": (close(spot, 0), close(spot, 60)),
             "S30": (close(spot, 0), close(spot, 30)),
             "C30": (close(perp, 0), close(perp, 30)),
             "F0": (price[a], price[a+30])}
    for d in (2, 5):
        paths["B"+str(d)] = (price[a+d], price[a+30])
        paths["F"+str(d)] = (price[a+d], price[a+d+30])
    return {key: np.where((x > 0) & (y > 0), np.sign(y-x), 9) for key, (x, y) in paths.items()}


def bridge(pool, clock, truth):
    all_valid = np.all(np.column_stack(list(truth.values())) != 9, axis=1)
    pred, baseline = clock.P.to_numpy(), clock.V.to_numpy()
    for side in (0, 1, -1):
        valid = all_valid & (pred == side) if side else all_valid
        n = valid.sum()
        check(n > 0, "empty matched side")
        for stage, prev in PREVIOUS.items():
            y = truth[stage][valid]
            win = pred[valid] == y
            was = pred[valid] == truth[prev][valid] if prev else win
            v = (baseline[valid] == y).sum()
            paper = ((pred[valid] > 0) == (y > 0)).sum() if stage == "S60" else None
            yield dict(pool=pool, side=side, stage=stage, prior=prev, n=n,
                       excluded=(len(clock) if not side else (pred == side).sum())-n,
                       hits=win.sum(), accuracy=win.mean(), v_hits=v, excess=(win.sum()-v)/n,
                       flat=(y == 0).sum(), paper_hits=paper,
                       fixed=(~was & win).sum(), spoiled=(was & ~win).sum())


def ceiling(both, fast, slow, k):
    # At most k successes per lag, at most all wins of the weaker lag.
    # Across both lags a retained decision can add at most one plus a both-hit bonus.
    return min(k, both+fast, both+slow, (k+both)//2)


def capacity(clock, labels):
    pred = clock.P.to_numpy()
    fast, slow = (labels.loc[clock.t, lag].to_numpy() == pred for lag in (2, 5))
    b, f, s = (fast & slow).sum(), (fast & ~slow).sum(), (~fast & slow).sum()
    budget = 24*20
    check(len(clock) >= budget, "K too small")
    upper = ceiling(b, f, s, budget)
    possible = max(k for k in range(len(clock)+1) if 10*ceiling(b, f, s, k) >= 7*k)
    return pd.DataFrame([dict(n=len(clock), both=b, fast_only=f, slow_only=s,
                              neither=len(clock)-b-f-s, keep=budget, max_min_hits=upper,
                              max_min_rate=upper/budget, max_at_70=possible,
                              max_monthly_at_70=possible/24)])


def months(clock):
    rows = []
    month = pd.to_datetime(clock.t, unit="ms", utc=True).dt.strftime("%Y-%m")
    for m in pd.date_range("2024-12", periods=24, freq="MS").strftime("%Y-%m"):
        g = clock[month == m]
        rows.append(dict(month=m, total=len(g), long=(g.P > 0).sum(), short=(g.P < 0).sum(),
                         ridge_agree=(g.P == g.R).sum(), reversal_agree=(g.P == g.V).sum()))
    return pd.DataFrame(rows)


def main(folder, arc, paper, out, dest):
    verify(HERE, "INPUT.sha256")
    verify(paper, "PAPER.sha256")
    for name in ("LOCK", "RESULTS"):
        verify(out.parent, name+".sha256")
    locked = pd.read_csv(out/"locked.csv")
    obs = pd.read_csv(out/"quotes.csv")
    labels = obs.pivot(index="t", columns="lag", values="actual")
    spot, perp = bars(folder, "spot"), bars(folder, "perp")
    price, _, _ = quotes(arc, perp)
    et = read(paper, "h1", "ET", labels=True)
    rows = []
    for group in ("H", "K"):
        clock = locked[locked.pool == group]
        truth = outcomes(clock.t.to_numpy(), spot, perp, price)
        for lag in (2, 5):
            side = truth["F"+str(lag)]
            check(np.array_equal(np.where(side == 9, 0, side), labels.loc[clock.t, lag]), "lag")
        valid = truth["S60"] != 9
        check(np.array_equal(truth["S60"][valid] > 0, et.loc[clock.t, "y"].to_numpy()[valid]), "spot")
        rows.extend(bridge(group, clock, truth))
    k = locked[locked.pool == "K"]
    dest.mkdir()
    frame = pd.DataFrame(rows)
    frame["paper_hits"] = frame.paper_hits.astype("Int64")
    save(frame, dest, "bridge")
    save(months(k), dest, "months")
    save(capacity(k, labels), dest, "capacity")
    save(market_checks(perp, arc, obs), dest, "sources")


if __name__ == "__main__":
    main(*map(Path, sys.argv[1:]))
