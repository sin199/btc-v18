"""Post-result A06 comparator using only volatility known at the impulse."""
import argparse
from pathlib import Path
from collections import defaultdict
from a06 import (HOME, D, CATEGORIES, checks, pd, np, source, starts, inputs,
                 outcomes, model)
from diagnostics import interval


def predict(venue, rows):
    b, v, buy = source(venue)
    t, side = starts(b[:, 4])
    use = (t >= D) & (t + 1 < len(b))
    i, d = t[use], side[use]
    features, ready, scale = inputs(b, v, buy, i, d)
    x = features["Price"][["log_vol", "vol_ratio"]]
    for seg, part in rows.groupby("seg"):
        begin = seg * D
        fit = np.flatnonzero(ready & (i >= begin - 90*D) & (i+12 < begin))
        test = np.searchsorted(i, part.i)
        assert np.array_equal(i[test], part.i) and ready[test].all()
        assert i[fit].max() + 12 < begin <= min(part.i)
        y, values, _ = outcomes(b[:begin], i[fit], d[fit])
        z = np.clip(values / scale[fit, None], -5, 5)
        probs, _ = model(x, fit, test, y, z, scale)
        for j, c in enumerate(CATEGORIES):
            assert np.allclose((y == j).mean(), part["Prior_"+c])
            rows.loc[part.index, "Vol_"+c] = probs[:, j]
    return rows


def main(out):
    checks()
    data = pd.read_csv(HOME/"results/calls.csv", float_precision="round_trip")
    eligible = data[data.ready & data.fitted]
    calls = pd.concat([predict(k, g.copy()) for k, g in eligible.groupby("venue")])
    tables = defaultdict(list)
    for (venue, phase), g in calls.groupby(["venue", "phase"]):
        key = dict(venue=venue, phase=phase)
        moved = (g.label != "neither").to_numpy()
        y = (g.label == "continue").to_numpy()
        truth = np.column_stack([y, moved & ~y, ~moved])
        errors = {}
        for name in ("Prior", "Vol", "Price"):
            p = g[[name+"_"+c for c in CATEGORIES]].to_numpy()
            pm = p[:, 0] + p[:, 1]
            assert (p > 0).all() and np.allclose(p.sum(1), 1)
            flag = pm >= .5
            hit = (flag & moved).sum()
            err = dict(path=np.square(p-truth).sum(1),
                       movement=np.square(pm-moved),
                       conditional=np.square(p[moved, 0]/pm[moved]-y[moved]))
            errors[name] = err
            tables["summary"].append(dict(**key, model=name, n=len(g), moved=moved.sum(),
                flagged=flag.sum(), hits=hit, continuation=(flag & y).sum(),
                reversal=(flag & moved & ~y).sum(), precision=hit/flag.sum() if flag.any() else np.nan,
                recall=hit/moved.sum(), **{k:e.mean() for k,e in err.items()}))
        if phase != "extra":
            for ref, candidate in (("Prior", "Vol"), ("Vol", "Price")):
                for k, base in errors[ref].items():
                    ix = g.i.to_numpy()
                    if k == "conditional":
                        ix = ix[moved]
                    tables["tests"].append(dict(**key, ref=ref, candidate=candidate, target=k,
                        **interval(ix, base-errors[candidate][k], phase)))
    out.mkdir(parents=True, exist_ok=False)
    calls[["venue", "phase", "seg", "i", "label"]+["Vol_"+c for c in CATEGORIES]].to_csv(
        out/"predictions.csv", index=False)
    for name, rows in tables.items():
        pd.DataFrame(rows).to_csv(out/(name+".csv"), index=False)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--output", required=True, type=Path)
    main(p.parse_args().output)
