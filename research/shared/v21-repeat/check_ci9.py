"""Independently reproduce V21 episode intervals from exported tables."""
import argparse
from pathlib import Path

import numpy as np
import pandas as pd

METRICS = ("net", "gap", "second")


def main_sample(x):
    return x.loc[(x.period == "main") & (x["shift"] == 0)
                 & (x.window == "open") & (x.side == -1)]


def statistics(ledger, pairs):
    g = main_sample(ledger)
    g = g.loc[(g.venue == "bn") & (g.rule == "base") & (g.prior >= 1)
              & (g.status == "fill")].set_index("t", verify_integrity=True)
    if g.empty or g.episode.isna().any() or not g.chosen.isin([True,False]).all():
        raise ValueError("Expected filled episode records with binary selections")
    episodes, ids = np.unique(g.episode.to_numpy(), return_inverse=True)
    m = len(episodes)
    values = g.funded.to_numpy(float)
    if not np.isfinite(values).all():
        raise ValueError("Missing funded outcome on a filled row")
    chosen = g.chosen.to_numpy(bool)
    targets = np.flatnonzero(chosen)
    seconds = np.flatnonzero(chosen & g.prior.eq(1).to_numpy())

    # Rebuild target-control edges by time. A control shared by two targets
    # contributes to each. Original match weights are not bootstrap weights.
    edges = main_sample(pairs)
    left = g.index.get_indexer(edges.t)
    right = g.index.get_indexer(edges.control_t)
    keep = (left >= 0) & (right >= 0)
    left, right = left[keep], right[keep]
    if (edges.loc[keep].duplicated(["t","control_t"]).any() or
            not chosen[left].all() or chosen[right].any() or (ids[left]==ids[right]).any()):
        raise ValueError("Invalid matched pair")

    def mean(x, counts):
        total = counts.sum()
        return np.dot(x,counts)/total if total else np.nan

    def draw(counts):
        freq = counts[ids]
        control_count = np.bincount(left, weights=freq[right], minlength=len(g))
        control_sum = np.bincount(left, weights=freq[right]*values[right], minlength=len(g))
        matched = (freq>0) & (control_count>0)
        gaps = values[matched] - control_sum[matched]/control_count[matched]
        return (mean(values[targets],freq[targets]), mean(gaps,freq[matched]),
                mean(values[seconds],freq[seconds]))

    point = draw(np.ones(m, dtype=int))
    rng = np.random.default_rng(2109)
    samples = np.empty((10000,3))
    for k, sampled_ids in enumerate(rng.integers(m, size=(10000,m))):
        samples[k] = draw(np.bincount(sampled_ids, minlength=m))
    rows = []
    for j, name in enumerate(METRICS):
        usable = samples[np.isfinite(samples[:,j]),j]
        lo, hi = (np.quantile(usable,[1/120,119/120]) if len(usable) else (np.nan,np.nan))
        rows.append(dict(metric=name, point=point[j], lo=lo, hi=hi, valid=len(usable)))
    return pd.DataFrame(rows).set_index("metric")


def check(folder):
    def read(name):
        return pd.read_csv(folder/name, float_precision="round_trip")
    actual = statistics(read("ledger.csv.gz"), read("pairs.csv"))
    ref = read("intervals.csv").set_index("metric", verify_integrity=True).loc[list(METRICS)]
    np.testing.assert_array_equal(actual.valid, ref.valid)
    cols = ["point","lo","hi"]
    np.testing.assert_allclose(actual[cols], ref[cols], atol=1e-8, rtol=0, equal_nan=True)
    print("Independent episode resampling verified:", ", ".join(METRICS))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("results", type=Path)
    check(parser.parse_args().results)
