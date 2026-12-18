"""Post-hoc annotation, never alters the original alert ledger."""
from pathlib import Path
from hashlib import sha256
import argparse
import numpy as np
import pandas as pd
from context import observe, reaction, STEP

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
D = 288


def candles(k):
    filename, width = ("binance.bin", 10) if k == "bn" else ("okx.bin", 9)
    chunks = [np.fromfile(ROOT/filename, dtype="<f8").reshape(365*D, width)[:, :5]]
    for folder in ("v19-window", "w03-abstain"):
        path = HERE.parent / folder
        file = path/"inputs/day.csv"
        manifest = dict(reversed(r.split("  ")) for r in (path/"INPUTS.sha256").read_text().splitlines())
        assert sha256(file.read_bytes()).hexdigest() == manifest["inputs/day.csv"]
        rows = pd.read_csv(file, float_precision="round_trip")
        data = rows.loc[rows.venue == k, ["t", "open", "high", "low", "close"]].to_numpy()
        assert data.shape == (D, 5)
        chunks.append(data)
    b = np.vstack(chunks)
    assert np.array_equal(b[:, 0], 1765843200000+STEP*np.arange(len(b)))
    assert np.isfinite(b).all() and (b[:, 3] > 0).all()
    for col in (1, 4):
        assert (b[:, 3] <= b[:, col]).all() and (b[:, col] <= b[:, 2]).all()
    return b.tolist()


def annotation(b, j):
    first = observe(b[j-48:j+1], b[j][0]+STEP)
    return dict(**first, second=reaction(first, b[j+1][0]+STEP, b[j+1][4]))


def net(d, entry, end):
    x, y = entry*(1+d*.0002), end*(1-d*.0002)
    return (10000*d*(y-x)-5*(x+y))/entry


def sample(b, k, name, start, stop):
    rows = []
    last = -100
    for j in range(start*D, stop*D-12):
        if j-last <= 12:
            continue
        # Prune non-candidates without using the next row.
        prior = b[j-48:j]
        if min(r[3] for r in prior) <= b[j][4] <= max(r[2] for r in prior):
            continue
        z = annotation(b, j)
        if z["state"] != "outside":
            continue
        last = j
        side = z["crossed_side"]
        failed = z["second"] == "failed"
        end = b[j+12][4]
        restored = failed and any(side*(r[4]-z["edge"]) > 0 for r in b[j+2:j+13])
        original = net(side, b[j+2][1], end)
        rows.append(dict(market=k, period=name, j=j, **z, restored=restored,
                         original=original, cancel=0.0 if failed else original,
                         reverse=net(-side, b[j+3][1], end) if failed else original))
    return pd.DataFrame(rows)


def main(dest):
    old = pd.read_csv(HERE/"results/alerts.csv", float_precision="round_trip")
    calls, summary, ledger, periods = [], [], [], []
    for k in ("bn", "okx"):
        b = candles(k)
        for method in ("Price", "R15", "Neutral"):
            seen = old[(old.market == k) & (old.method == method)].copy()
            context = pd.DataFrame([annotation(b, j) for j in seen.i], index=seen.index)
            seen = seen.join(context)
            assert (seen.t == seen.at_ms).all()
            same = (seen.s == seen.crossed_side) & (seen.state == "outside")
            seen["aligned"] = same
            calls.append(seen)
            for group in ("held", "failed"):
                x = seen[same & (seen.second == group)]
                summary.append(dict(market=k, method=method, alerts=len(seen), aligned=same.sum(),
                    group=group, n=len(x), hit=x.hit.sum(), early=x.early.sum(),
                    unmatched=(~x.hit).sum(), correct=x.right.sum(), net_positive=(x.net_bp > 0).sum(),
                    mean_bp=x.net_bp.mean(), zero_delta_per_original_bp=-x.net_bp.sum()/len(seen)))
        for name, start, stop in (("prior180", 95, 275), ("last90", 275, 365), ("extra2", 365, 367)):
            z = sample(b, k, name, start, stop)
            ledger.append(z)
            lost = z[z.second == "failed"]
            periods.append(dict(market=k, period=name, n=len(z), failed=len(lost),
                fraction=len(lost)/len(z), restored=lost.restored.sum(),
                failed_follow_bp=lost.original.mean(), failed_reverse_bp=lost.reverse.mean(),
                all_follow_bp=z.original.mean(), all_cancel_bp=z.cancel.mean(), all_flip_bp=z.reverse.mean()))
    dest.mkdir(parents=True, exist_ok=False)
    for name, table in [("calls", pd.concat(calls)), ("summary", pd.DataFrame(summary)),
                        ("ledger", pd.concat(ledger)), ("periods", pd.DataFrame(periods))]:
        table.to_csv(dest/(name+".csv"), index=False)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, required=True)
    main(parser.parse_args().output)
