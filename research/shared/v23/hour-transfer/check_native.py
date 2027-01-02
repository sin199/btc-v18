"""Replay native data independently of the prediction and scoring modules."""
from bisect import bisect_left, insort
from datetime import datetime, timezone
import json
from pathlib import Path
import sys

import numpy as np
import pandas as pd

import check_paths as cash
import check_stats as stats

H, M, DAY = cash.HOUR, cash.MIN, stats.DAY
START, END = cash.START, cash.END


def columns(frame, prefix, width):
    return np.array([getattr(frame, prefix+str(i)) for i in range(width)])


def spot_features(folder):
    path = folder/"spot.npy"
    cash.require(cash.digest(path) == "a87f33dd432a12e550c2739701998c62538a8256a3bc747127d7338b83dd0608",
                 "spot tape")
    tape = np.load(path, mmap_mode="r", allow_pickle=False)
    window = []
    data = {}
    for t in range(cash.PRICE_START-30*DAY+H, END, H):
        price = int(tape[(t-cash.BAR_START)//M-1, 3])/100
        cash.require(price > 0, "spot")
        if window:
            change = price-window[-1]
            gain, loss = max(change, 0), max(-change, 0)
            if len(window) == 1:
                up, dn = gain, loss
            else:
                up, dn = (13*up+gain)/14, (13*dn+loss)/14
        window.append(price)
        if len(window) > 24:
            window.pop(0)
        if t >= cash.PRICE_START:
            z = (price-np.mean(window))/np.std(window, ddof=1)
            data[t] = (price/window[-2]-1, z, 100*up/(up+dn+1e-12))
    return data


def month_start(year, month):
    return int(datetime(year, month, 1, tzinfo=timezone.utc).timestamp())*1000


def check_fit(directory, spot, raw):
    fit = pd.read_csv(directory/"fit.csv", float_precision="round_trip")
    grid = pd.read_csv(directory/"predictions.csv", float_precision="round_trip")
    cash.require(len(fit) == 24 and grid.t.tolist() == list(range(START, END, H)), "coverage")
    grid = grid.set_index("t")
    limits = [month_start(2024+(11+k)//12, (11+k)%12+1) for k in range(25)]
    largest = 0.
    max_score_error = 0.
    calls = {}
    for r, left, right in zip(fit.itertuples(), limits, limits[1:]):
        train = list(range(left-365*DAY, left-7*DAY, H))
        cash.require((r.start, r.end, r.first, r.last) == (left, right, train[0], train[-1]), "split")
        x, y = [], []
        for t in train:
            a, b = raw[t, 2], raw[t, 5]
            if a["gross_long"] is None or b["gross_long"] is None:
                continue
            cash.require(t+35*M+b["exit_ms"] < left-7*DAY, "immature outcome")
            x.append(spot[t])
            y.append([int(a["actual"] == b["actual"] == s) for s in (1, -1)])
        cash.require(len(x) == r.n and r.excluded == len(train)-len(x), "missing label")
        cash.require(list(np.sum(y, axis=0)) == [r.both_up, r.both_down], "signed labels")
        mu, sd = np.mean(x, axis=0), np.std(x, axis=0)
        for field, value in (("mu", mu), ("sd", sd)):
            np.testing.assert_allclose(columns(r, field, 3), value, rtol=0, atol=1e-9)

        def linear(rows):
            return np.column_stack([np.ones(len(rows)), (rows-mu)/sd])

        # Verify the unique optimum via the gradient of the convex objective.
        beta = np.stack([columns(r, field, 4) for field in ("long", "short")])
        design = linear(x)
        p = 1/(1+np.exp(-design @ beta.T))
        grad = (p-y).T @ design/len(x)
        grad[:, 1:] += beta[:, 1:]/10
        largest = max(largest, float(np.abs(grad).max()))
        cash.require(largest < 1e-9, "coefficients")
        hours = list(range(left-30*DAY, right, H))
        p = 1/(1+np.exp(-linear([spot[t] for t in hours]) @ beta.T))
        values = [round(float(u-v), 9) for u, v in p]
        rank = sorted(values[:720])
        for k in range(720, len(hours)):
            key, score = hours[k], values[k]
            low, high = rank[11], rank[-12]
            record = grid.loc[key]
            delta = np.abs(record[["score", "low", "high"]].to_numpy()-[score, low, high])
            max_score_error = max(max_score_error, float(delta.max()))
            cash.require(max_score_error <= 1.01e-9 and record.start == left, ("score", key))
            side = int(score > 0)-int(score < 0)
            alert = (side == 1 and score >= high) or (side == -1 and score <= low)
            cash.require(record.direction == side and record.send == int(alert), ("decision", key))
            if alert:
                calls[key] = side
            rank.pop(bisect_left(rank, values[k-720]))
            insort(rank, score)
    return calls, dict(models=len(fit)*2, hours=len(grid), total_train=int(fit.n.sum()),
                       excluded=int(fit.excluded.sum()), calls=len(calls),
                       gradient_max=largest, max_rounded_score_error=max_score_error)


def check_tables(directory, raw, clocks, wave):
    groups = {name: [] for name in ("summary", "recent", "monthly", "waves", "switch")}
    daily = np.zeros((730, 4, 2, 2), dtype=np.int64)
    for i, (arm, stream) in enumerate(clocks.items()):
        times = list(stream)
        labels = [datetime.fromtimestamp(t//1000, timezone.utc).strftime("%Y-%m") for t in times]
        for j, d in enumerate((2, 5)):
            records = [(s, raw[t, d]) for t, s in stream.items()]
            for side in (0, 1, -1):
                for key, start in (("summary", START), ("recent", month_start(2026, 6))):
                    subset = [r for t, r in zip(times, records) if t >= start and side in (0, r[0])]
                    row = cash.aggregate("", arm, d, side, subset)
                    del row["pool"]
                    groups[key].append(row)
            for month in range(11, 35):
                stamp = f"{2024+month//12}-{month%12+1:02d}"
                subset = [r for m, r in zip(labels, records) if m == stamp]
                row = cash.aggregate("", arm, d, 0, subset)
                del row["pool"], row["side"]
                groups["monthly"].append(dict(**row, month=stamp, longs=sum(s == 1 for s, q in subset)))
            for t, s in stream.items():
                daily[(t-START)//DAY, i, j] += [1, int(raw[t, d]["actual"] == s)]
            if arm in ("V", "P"):
                diff = [t for t in stream if stream[t] != clocks["N"][t]]
                groups["switch"].append(dict(lag=d, versus=arm, flip=len(diff),
                                             fixed=sum(raw[t, d]["actual"] == clocks["N"][t] for t in diff),
                                             spoiled=sum(raw[t, d]["actual"] == stream[t] for t in diff)))
        frame = pd.DataFrame({"P": stream}).sort_index()
        for name in stats.ARMS:
            frame[name] = frame.P
        alt = stats.wave_counts({"J": frame}, wave)
        groups["waves"].extend(alt[alt.arm == "P"].drop(columns="pool").assign(arm=arm).to_dict("records"))
    rng = np.random.default_rng(2411)
    totals = stats.bootstrap(daily, rng.integers(730, size=(10000, 105)))
    joined = np.concatenate([daily.sum(axis=0)[None], totals])
    rate = joined[..., 1]/joined[..., 0]
    intervals = []
    for d, lag in enumerate((2, 5)):
        for i, name in enumerate(("N", "N-V", "N-P", "N-K")):
            x = rate[:, 0, d]-(rate[:, i, d] if i else 0)
            lo, hi = np.percentile(x[1:], [2.5, 97.5])
            intervals.append(dict(lag=lag, contrast=name, estimate=x[0], lo=lo, hi=hi, empty=0))
    result = {}
    for name, group in groups.items():
        keys = ["arm", "lag", "month" if name == "monthly" else "side"]
        if name == "switch":
            keys = ["lag", "versus"]
        cash.compare(pd.DataFrame(group), directory/(name+".csv"), keys)
        result[name] = len(group)
    result["intervals"] = stats.compare(pd.read_csv(directory/"intervals.csv", float_precision="round_trip"),
                                       pd.DataFrame(intervals), ["lag", "contrast"], "native")
    return result


def main(folder, arc, out, dest, report):
    market = cash.read_market(folder, arc)
    raw = {(t, d): cash.replay(market, t, d) for t in range(cash.PRICE_START, END, H) for d in (2, 5)}
    spot = spot_features(folder)
    selected, checks = check_fit(dest, spot, raw)
    pools, _, wave = stats.inputs(out, arc/"premium/market/waves.csv.gz")
    clocks = {"N": selected, "V": {t: 1 if spot[t][0] < 0 else -1 for t in selected},
              "P": {t: int(pools["H"].at[t, "P"]) for t in selected}, "K": pools["K"].P.to_dict()}
    tables = check_tables(dest, raw, clocks, wave)
    with report.open("x") as f:
        json.dump(dict(verified=True, fit=checks, price_pairs=len(raw), tables=tables),
                  f, indent=2, allow_nan=False)
        f.write("\n")


if __name__ == "__main__":
    main(*map(Path, sys.argv[1:]))
