"""Frozen A03. Only closed bars and the venue's own tape enter the design."""
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
A02 = HERE.parent / "a02-timing"
sys.path.insert(0, str(A02))
from signals import BAR, D, FOLDS, ROOT, features, fire, snapshot, windows
from run import measure, opportunities, summary, weight_matrix, write

sys.path.insert(0, str(ROOT / "codex-b"))
from evaluate import eligible, targets
from features import flow_factors
import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingClassifier

NEW = ("Core", "Flow", "Levels", "A03")
BASE = ("Price", "R15", "Neutral", "A02")


def levels(b):
    """At j+1 the test is against the same boundary known BEFORE j."""
    n = len(b)
    day = b[:, 0].astype("int64") // 86400000
    c = pd.Series(b[:, 4])
    unit = pd.Series(b[:, 2] - b[:, 3]).shift().rolling(12).mean().clip(lower=1e-9)
    data, borders = {}, {}
    for size in (12, 48, D):
        crossed = []
        for name, sign, col in (("hi", 1, 2), ("lo", -1, 3)):
            prefix = f"{name}{size}_"
            x = pd.Series(sign * b[:, col])
            if size == D:
                assert b[0, 0] % 86400000 == 0
                # At UTC 00:00 the last 288 rows are the previous complete day.
                boundary = x.shift().rolling(D).max().where(np.arange(n) % D == 0).ffill()
                before = x.groupby(day).cummax().groupby(day).shift()
                spent = before > boundary
                data[prefix+"spent"] = spent
            else:
                boundary = x.shift().rolling(size).max()
                spent = pd.Series(False, index=x.index)
                data[prefix+"equal"] = (boundary - boundary.shift(size)).abs() <= boundary.abs()*0.0003
            borders[prefix] = (sign * boundary).to_numpy()
            through = x > boundary
            crossed.append(through)
            fresh = through & ~spent
            close_out = sign*c > boundary
            wick = fresh & ~close_out
            broken = fresh & close_out
            still_out = sign*c > boundary.shift()
            prev_break = broken.shift(fill_value=False)
            data.update({
                prefix+"gap": (boundary - sign*c.shift()) / unit,
                prefix+"close": (sign*c - boundary) / unit,
                prefix+"wick": wick,
                prefix+"break": broken,
                prefix+"held": prev_break & still_out,
                prefix+"failed": prev_break & ~still_out,
                prefix+"rebreak": wick.shift(fill_value=False) & still_out,
            })
        data[f"both{size}"] = crossed[0] & crossed[1]
    return pd.DataFrame(data).astype(float), borders


def design(b, market):
    core = features(b)
    c = pd.Series(b[:, 4])
    for w in (1, 3, 12, 48, D):
        core[f"r{w}"] = np.log(c / c.shift(w))
    width = np.maximum(b[:, 2]-b[:, 3], 1e-9)
    core["location"] = (c-b[:, 3])/width
    core["body"] = (c-b[:, 1])/width
    flow, _ = flow_factors(market, b)
    level, borders = levels(b)
    blocks = {"core": core.to_numpy(), "flow": flow, "levels": level.to_numpy()}
    return blocks, level, borders


def labels(b):
    _, _, universe = targets(b)
    y = np.zeros((len(b), 2), dtype=np.uint8)
    for e, first, s in universe.itertuples(index=False, name=None):
        ok = eligible(e, first, s, b)
        y[ok[ok <= first-2], 0 if s == 1 else 1] = 1
    return y


def scores(x, y, fit, predict):
    out = []
    for side in y.T:
        model = HistGradientBoostingClassifier(max_iter=75, max_leaf_nodes=7,
            learning_rate=0.06, min_samples_leaf=180, l2_regularization=10,
            early_stopping=False, random_state=1831)
        assert 0 < side[fit].sum() < len(fit)
        model.fit(x[fit], side[fit])
        out.append(model.predict_proba(x[predict])[:, 1])
    return np.column_stack(out)


def predict(b, market, mask, ref, blocks):
    y = labels(b)
    pieces, folds = [], []
    for seg in FOLDS:
        fit, cal, test = windows(seg, mask)
        idx = np.r_[cal, test]
        for v in ("core", "levels"):
            assert np.isfinite(blocks[v][np.r_[fit, idx]]).all()
        rows = dict(market=market, i=test, seg=seg, ts_ms=b[test, 0].astype("int64")+BAR)
        for method in NEW:
            keys = ["core"]
            if method in ("Flow", "A03"):
                keys.append("flow")
            if method in ("Levels", "A03"):
                keys.append("levels")
            x = np.column_stack([blocks[k] for k in keys])
            assert not np.isinf(x).any()
            up, dn = scores(x, y, fit, idx).T
            cut = np.quantile(np.maximum(up[:len(cal)], dn[:len(cal)]), 0.98)
            rows[method+"_up"] = up[len(cal):]
            rows[method+"_dn"] = dn[len(cal):]
            rows[method+"_cut"] = cut
            folds.append(dict(market=market, method=method, seg=seg, predictors=x.shape[1],
                fit=len(fit), fit_up=y[fit, 0].sum(), fit_dn=y[fit, 1].sum(),
                fit_label_end=fit[-1]+12, cal_start=cal[0], cal=len(cal), cal_end=cal[-1]+12,
                test_start=test[0], test=len(test), cutoff=cut,
                missing_fit=np.isnan(x[fit]).any(axis=1).sum(),
                missing_test=np.isnan(x[test]).any(axis=1).sum()))
        pieces.append(pd.DataFrame(rows))
    trace = pd.concat(pieces, ignore_index=True)
    refs = ref[ref.market == market].reset_index(drop=True)
    for key in ("i", "ts_ms", "seg"):
        np.testing.assert_array_equal(trace[key], refs[key])
    trace[list(BASE)] = refs[list(BASE)]
    for method in NEW:
        up, dn = (trace[method+"_"+s].to_numpy() for s in ("up", "dn"))
        side = np.sign(up-dn).astype(int)
        best = np.maximum(up, dn)
        cut = trace[method+"_cut"].to_numpy()
        sent = fire(trace.i.to_numpy(), side, best, cut)
        trace[method] = sent
        trace[method+"_why"] = np.select([sent != 0, side == 0, best < cut],
                                           ["sent", "tie", "below"], default="cooldown")
    return trace, folds
