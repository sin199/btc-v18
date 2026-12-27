"""Fit two logistic regressions per original side, source, block and covariate set."""
from pathlib import Path
import sys
import warnings
import numpy as np
import pandas as pd
from sklearn.exceptions import ConvergenceWarning
from sklearn.linear_model import LogisticRegression

from near.inputs import DAY, MIN, csv
from premium.files import check, dump
from .source import verify
from .features import ALL, CONTROL, SPECS, SHIFT, build

METHODS = ["O", "C", "M", "X", "L", "Z"]
KEY = ["panel", "block", "O"]


def labels(f):
    return np.column_stack([(f.E3.eq(d*f.O) & f.E6.eq(d*f.O)).astype(int) for d in (1, -1)])


def fit(f, start):
    check((f.t + 37*MIN <= start-DAY).all() and (f.block == start).all(), "training embargo")
    check(f.t.is_unique and f.O.abs().eq(1).all() and f.ok.eq(1).all(), "training inclusion")
    y = labels(f)
    model = {"n": len(f), "positive": y.sum(axis=0).tolist(),
             "last_close": int(f.t.max()+37*MIN) if len(f) else None}
    if len(f) < 200 or min(y.sum(0)) == 0 or max(y.sum(0)) == len(f):
        model["skip"] = True
        return model
    a = f[ALL].to_numpy()
    lo, hi = np.quantile(a, [.005, .995], axis=0, method="linear")
    clipped = np.clip(a, lo, hi)
    mu, sd = clipped.mean(0), clipped.std(0)
    sd[sd == 0] = 1
    x = (clipped-mu)/sd
    model.update(skip=False, lower=lo.tolist(), upper=hi.tolist(), mean=mu.tolist(), scale=sd.tolist())
    for name, fields in SPECS.items():
        check(fields == ALL[:len(fields)], "model nesting")
        design = x[:, :len(fields)]
        model[name] = []
        for target in y.T:
            lr = LogisticRegression(C=.01, fit_intercept=True, max_iter=200, tol=1e-10,
                                    solver="newton-cholesky")
            with warnings.catch_warnings():
                warnings.simplefilter("error", ConvergenceWarning)
                lr.fit(design, target)
            model[name].append(np.r_[lr.intercept_, lr.coef_[0]].tolist())
    return model


def forecast(f, model, name):
    """A negative difference is the only condition for reversing a signed forecast."""
    active = f.ok.eq(1).to_numpy() & (not model["skip"])
    score = np.zeros(len(f), dtype="int64")
    if active.any():
        check(f.loc[active, "t"].min() >= model["last_close"]+DAY, "live block before cutoff")
        check(f.loc[active, "asof"].le(f.loc[active, "t"]-10*MIN).all(), "snapshot ahead")
        x = np.clip(f.loc[active, ALL].to_numpy(), model["lower"], model["upper"])
        x = (x-model["mean"])/model["scale"]
        beta = np.subtract(*model[name])
        z = beta[0] + x[:, :len(beta)-1] @ beta[1:]
        check(np.isfinite(z).all(), "invalid logit")
        score[active] = np.rint(z*1e8).astype("int64")
    return active.astype(int), score, f.O.to_numpy()*np.where(score < 0, -1, 1)


def run(cache, market, folder):
    verify("PLAN", "SOURCE_CODE", "SOURCES", "INPUT_CODE", "FIT_CODE")
    train, live = build(cache, market)
    folder.mkdir()
    train["used"] = (train.ok.eq(1) & train.O.ne(0)).astype(int)
    train["support"], train["oppose"] = [train.used*y for y in labels(train).T]
    cols = ["panel","block","t","O","orig","asof","prices","metrics","used","support","oppose"]
    csv(train[cols+ALL], folder/"training.csv.gz")
    for mode, frame in live.items():
        check(frame.t.equals(live["X"].t), "matching news clocks")
        check(frame["asof"].eq(live["X"]["asof"]-SHIFT[mode]*MIN).all(), "delayed inputs")
    snapshots = pd.concat([f.assign(version=v) for v, f in live.items()], ignore_index=True)
    csv(snapshots[["version", "panel","block","t","O","orig","asof","prices","metrics","ok"]+ALL],
        folder/"features.csv.gz")
    models, decisions, stats = [], [], []
    for (panel, block, d), sample in live["X"].groupby(KEY, sort=True):
        section = train[(train.panel == panel)&(train.block == block)&(train.O == d)]
        model = fit(section[section.used == 1], int(block))
        model.update(panel=panel, block=int(block), side=int(d))
        models.append(model)
        votes = sample[["window","panel","block","t","orig","O"] + CONTROL].copy()
        for v in METHODS[1:]:
            subset = live[v if v in SHIFT else "X"].loc[sample.index]
            check(subset.t.equals(sample.t), "clock mismatch")
            method = v if v in SPECS else "X"
            votes[v+"_used"], votes[v+"_margin"], votes[v] = forecast(subset, model, method)
        decisions.append(votes)
        stats.append(dict(panel=panel, block=block, side=d, eligible=len(section), valid=model["n"],
                          support=model["positive"][0], oppose=model["positive"][1], test=len(sample),
                          last_label=model["last_close"], skipped=int(model["skip"])))
    check(len(models) == 24, "sides by source and half-year")
    dump(dict(fields=SPECS, fits=models), folder/"fits.json")
    csv(pd.DataFrame(stats), folder/"groups.csv")
    all_rows = pd.concat(decisions, ignore_index=True).sort_values("t").reset_index(drop=True)
    check(all_rows[METHODS].abs().eq(1).all().all() and all_rows.t.is_unique and
          all_rows.t.equals(live["X"].t.sort_values().reset_index(drop=True)), "locked vote coverage")
    csv(all_rows, folder/"votes.csv.gz")
    by = []
    for (panel, window), g in all_rows.groupby(["panel", "window"]):
        for v in METHODS:
            by.append(dict(panel=panel, window=window, model=v, n=len(g), longs=int((g[v]==1).sum()),
                           changed=int(g[v].ne(g.O).sum()), fallback=0 if v=="O" else int((g[v+"_used"]==0).sum())))
    csv(pd.DataFrame(by), folder/"counts.csv")
    print("fit", int(train.used.sum()), "of", len(train), "selected", len(all_rows))
    print(pd.DataFrame(by).to_string(index=False))


if __name__ == "__main__":
    run(*map(Path, sys.argv[1:]))
