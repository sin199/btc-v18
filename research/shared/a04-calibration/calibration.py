"""Chronological probability correction for fixed issued alerts, no model refit."""
import numpy as np
import pandas as pd
from scipy.special import expit, logit
from scipy.optimize import brentq
from sklearn.metrics import roc_auc_score

DAY = 288
LOOKBACK = 60*DAY
MIN_ROWS = 30
CUTS = np.array([0., .1, .2, .4, .6, .8, 1.])
TARGETS = ("event", "profit")


def correct(score, prior_scores, prior_labels):
    """Offset fit is one-dimensional and monotone. No prediction beyond 0..1."""
    if len(prior_scores) < MIN_ROWS:
        return 0., float(score)
    old = logit(np.clip(prior_scores, 1e-6, 1-1e-6))
    hits = prior_labels.sum()
    offset = brentq(lambda b: expit(old+b).sum()-hits+10*b, -32., 32.)
    return offset, expit(logit(np.clip(score, 1e-6, 1-1e-6))+offset)


def sequential(records):
    # Caller provides one venue ordered by decision index. Only labels in
    # [i - 60d, i - 12) may enter either adjustment. No warm/cal rows.
    if records.venue.nunique() != 1 or records.cal.any() or records.warm.any():
        raise ValueError("expected one venue and issued test rows")
    idx = records.i.to_numpy()
    if (np.diff(idx) <= 0).any() or not records.Neutral.isin([-1, 1]).all():
        raise ValueError("invalid signal sequence")
    scores = {k: records["p_"+k].to_numpy() for k in (*TARGETS, "path")}
    labels = {k: records[k].to_numpy(dtype=int) for k in TARGETS}
    if any(not ((x >= 0) & (x <= 1)).all() for x in scores.values()):
        raise ValueError("invalid score")
    rows = []
    for pos, i in enumerate(idx):
        if i < 155*DAY:
            continue
        left, right = np.searchsorted(idx, [i-LOOKBACK, i-12])
        past = slice(left, right)
        n = right-left
        assert right <= pos
        row = dict(i=i, n=n, last_label=idx[right-1]+12 if n else np.nan,
                   first_input=idx[left] if n else np.nan)
        for k, x in scores.items():
            cut = np.quantile(x[past], .80) if n >= MIN_ROWS else np.nan
            row["cut_"+k] = cut
            row["high_"+k] = bool(x[pos] >= cut)
            if k in TARGETS:
                y = labels[k][past]
                row["base_"+k] = y.mean() if n else .5
                row["b_"+k], row["q_"+k] = correct(x[pos], x[past], y)
        rows.append(row)
    return pd.DataFrame(rows)


def metrics(y, p):
    return dict(n=len(y), actual=y.mean(), predicted=p.mean(),
                brier=np.mean((p-y)**2),
                auc=roc_auc_score(y, p) if np.unique(y).size == 2 else np.nan)


def assess(frame, tables, venue, phase):
    for target in TARGETS:
        choices = ["p_"+target, "q_"+target, "base_"+target, "half"]
        if target == "event":
            choices.append("p_vol")
        for method in choices:
            meta = dict(venue=venue, phase=phase, target=target, method=method)
            y = frame[target].to_numpy(dtype=int)
            p = frame[method].to_numpy() if method != "half" else np.full(len(y), .5)
            tables["quality"].append(dict(**meta, **metrics(y, p)))
            for seg in frame.seg.unique():
                mask = frame.seg.to_numpy() == seg
                tables["segments"].append(dict(**meta, seg=seg, **metrics(y[mask], p[mask])))
            if method in ("q_"+target, "p_"+target):
                bins = np.searchsorted(CUTS[1:-1], p, side="right")
                for group in range(len(CUTS)-1):
                    mask = bins == group
                    vals = metrics(y[mask], p[mask]) if mask.any() else dict(n=0)
                    tables["bins"].append(dict(**meta, lower=CUTS[group], upper=CUTS[group+1], **vals))


def paired_difference(frame, start, end):
    """Resample UTC opening days, pairing losses on the exact same calls."""
    days = end-start
    day = frame.i.to_numpy()//DAY-start
    assert day.min() >= 0 and day.max() < days
    y = frame.event.astype(int)
    raw = (frame.p_event-y)**2
    after = (frame.q_event-y)**2
    baseline = (frame.base_event-y)**2
    rng = np.random.default_rng(190405)
    offsets = rng.integers(0, days, (10000, (days+6)//7, 1))
    ix = ((offsets+np.arange(7)) % days).reshape(10000, -1)[:, :days]
    num = np.bincount(day, weights=raw-after, minlength=days)[ix].sum(1)
    den = np.bincount(day, minlength=days)[ix].sum(1)
    draws = num[den > 0]/den[den > 0]
    lo, hi = np.quantile(draws, [.0125, .9875])
    return dict(n=len(day), delta=(raw-after).mean(), lo=lo, hi=hi,
                valid=len(draws), vs_frequency=(baseline-after).mean())
