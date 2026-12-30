"""Independent trade substitution. Start at monthly file inventories, end at all score cells."""
from calendar import monthrange
from hashlib import sha256
from pathlib import Path
import json
import sys

import numpy as np
import pandas as pd

from .audit_source import S, E, M, COLD, HERE, history, read, period, stamp, require, write
from .audit_predict import A, B, D, refit, vector, labels
from .audit_market import data, episodes, check_path, agree
from .audit_grade import accum, TALLY, FINANCE, RATIOS

DIR = HERE/"versions"


def digest(arr):
    return sha256(arr.astype("<i8", copy=False).tobytes()).hexdigest()


def lines(folder, job, month):
    # Integer units from ZIP strings. Nonzero discarded decimals are a hard error.
    n = int(job["expected"])
    original = np.full((n, 3), -1, dtype=np.int64)
    if job["status"] == "OK":
        path = folder/Path(job["url"]).name
        require(sha256(path.read_bytes()).hexdigest() == job["sha256"], "candle source")
        a = pd.read_csv(path, header=None, usecols=[0, 5, 8, 9], dtype=str)
        if a[0].iloc[0] == "open_time":
            a = a.iloc[1:]
        minute, offset = np.divmod(a[0].to_numpy(np.int64)-month, M)
        require(not offset.any() and minute.min() >= 0 and minute.max() < n and
                (np.diff(minute) > 0).all() and len(minute) == int(job["rows"]), "candle rows")
        unit = 3 if job["venue"] == "um" else 0
        for k, col in [(0, 5), (1, 9)]:
            values = []
            for s in a[col]:
                whole, _, frac = s.partition(".")
                if frac[unit:].strip("0"):
                    raise RuntimeError("non-integral volume")
                values.append(int(whole+frac[:unit].ljust(unit, "0")))
            original[minute, k] = values
        original[minute, 2] = a[8].to_numpy(np.int64)
    present = original[:, 0] >= 0
    net = 2*original[:, 1]-original[:, 0]
    require(digest(np.where(present, net, -(2**63))) == job["flow_sha256"], "candle net")
    return original


def reconstruct(folder, ticks, old, other):
    contracts = {(r["symbol"], r["month"]): r for r in read(HERE/"inputs/quarters.csv")}
    evidence = {(r["symbol"], r["month"]): r for r in read(HERE/"raw/archive.csv")}
    require((len(contracts), len(evidence)) == (160, 153), "inventory")
    changes = pd.read_csv(HERE/"raw/differences.csv.gz")
    diffs = {(r.symbol, r.start): tuple(r[2:]) for r in changes.itertuples(index=False)}
    require(len(diffs) == len(changes), "unique discrepancies")
    ages = pd.read_csv(DIR/"age.csv")
    checked = count = 0
    for j in range(2021*12+11, 2026*12+11, 3):
        end = period(j+3)
        friday = end.replace(day=monthrange(end.year, end.month)[1])
        expiry = friday.day-(friday.weekday()-4) % 7
        day = end.replace(day=expiry).strftime("%y%m%d")
        a, b, base = stamp(period(j)), stamp(end), stamp(period(j-1))
        roster = ages[ages.h.between(a, b-1)]
        seg = slice((a-S)//(5*M), (b-S)//(5*M))
        for col, ticker, prefix in [(2, "BTCUSDT_", "u_"), (3, "BTCUSD_", "c_")]:
            symbol = ticker+day
            full, raw, last = [], [], []
            for current in range(j-1, j+3):
                month = stamp(period(current))
                key = (symbol, period(current).strftime("%Y-%m"))
                job = contracts.pop(key)
                candle = lines(folder, job, month)
                mask = candle[:, 0] >= 0
                if job["status"] == "OK":
                    r = evidence.pop(key)
                    with np.load(ticks/Path(r["key"]).with_suffix(".npz").name, allow_pickle=False) as cache:
                        t = cache["table"]
                        note = json.loads(cache["note"].item())
                    require(digest(t) == r["minute_sha256"] and all(str(v) == r[k] for k, v in note.items())
                            and t.shape == (len(candle), 4), "trade inventory")
                    count += int(t[:, 2].sum())
                    active = t[:, 2] > 0
                    require(np.array_equal((t[active, 3]-month)//M, np.where(active)[0])
                            and (t[~active] == 0).all(), "last price clock")
                    varying = (mask & np.any(t[:, :3] != candle, axis=1)) | (active & ~mask)
                    for i in np.where(varying)[0]:
                        e = (Path(job["url"]).name, int(mask[i]), *candle[i], *t[i])
                        require(diffs.pop((symbol, month+i*M)) == e, ("quantity differences", key, i))
                else:
                    require(job["status"] == "HTTP404" and not mask.any(), "missing archive")
                    t = np.zeros((len(mask), 4), dtype=np.int64)
                for values, series in [(candle, full), (t, raw)]:
                    v = (2*values[:, 1]-values[:, 0]).tolist()
                    for i in np.flatnonzero(~mask):
                        v[i] = None
                    series.extend(v)
                last.extend(t[:, 3].tolist())
            for values, grid in [(full, old), (raw, other)]:
                z = history(values)[(a-base)//(5*M):-1]
                require(np.array_equal(z, grid[seg, col]), ("fixed point", symbol))
            for u in roster.to_dict("records"):
                k = (u["h"]-base)//M
                v = (u["h"]-S)//(5*M)
                age = max(last[k-15:k])
                delta = [x != y for x, y in zip(full[k-10095:k], raw[k-10095:k], strict=True)]
                values = (symbol, age, u["h"]-age, sum(delta), sum(delta[-15:]),
                          sum(full[k-15:k]), sum(raw[k-15:k]), old[v, col], other[v, col])
                cols = "contract last age_ms diff7d15 diff15 bar_net tape_net old new".split()
                require(values == tuple(u[prefix+n] for n in cols), ("freshness rows", u["h"]))
                checked += 1
    require(not (contracts or evidence or diffs) and len(ages)*2 == checked, "complete archive")
    require(np.array_equal(ages.age_ms, np.maximum(ages.c_age_ms, ages.u_age_ms)) and
            np.array_equal(ages.any_changed, (ages.u_old != ages.u_new) | (ages.c_old != ages.c_new)), "ages")
    for grid in (old, other):
        u, c = grid[:, 2], grid[:, 3]
        wanted = np.where((u == COLD) | (c == COLD), COLD,
                          np.where(np.sign(u) == np.sign(c), np.sign(c)*np.minimum(abs(u), abs(c)), 0))
        require(np.array_equal(grid[:, 4], wanted) and np.array_equal(grid[:, 7],
                (grid[:, 5] == 1) & (grid[:, 6] == 1) & (grid[:, 1] != COLD) & (wanted != COLD)), "clock")
    require(np.array_equal(other[:, [0, 1, 5, 6, 7]], old[:, [0, 1, 5, 6, 7]]), "unchanged eligibilities")
    return dict(unique_trades=count, discrepancies=len(changes), age_checks=checked)


def calls_and_fits(p, original, grid, calls, models):
    times = S+(grid[:, 0]+1)*M
    ids = np.where(grid[:, 7] == 1)[0]
    orig = pd.read_csv(HERE/"lock/calls.csv")
    require(np.array_equal(calls[["clock", "h", "d", "window", "month", "block"]],
                           orig[["clock", "h", "d", "window", "month", "block"]]), "same roster")
    require(np.array_equal(calls.loc[calls.clock == "Q", "d"], pd.read_csv(DIR/"age.csv").d), "all ages")
    ranges = dict(past=(S, A), primary=(A, B), recent=(B, E))
    for row in read(DIR/"slots.csv"):
        start, end = ranges[row["window"]]
        on = (times >= start) & (times < end)
        x, y = original[on], grid[on]
        changed = x != y
        vals = [len(x), x[:, 7].sum(), y[:, 7].sum(), changed[:, 7].sum(), *changed[:, 2:5].sum(axis=0),
                (changed[:, 2:4].any(axis=1) & (x[:, 7] == 1)).sum()]
        require(vals == list(map(int, list(row.values())[1:])), "slot counts")
    for row in read(DIR/"movement.csv"):
        sel = (calls.clock == row["clock"]) & (calls.window == row["window"])
        cols = ["First", "Base", "Close"]
        vals = [sel.sum()]*3+[0, 0]+(calls.loc[sel, cols] != orig.loc[sel, cols]).sum().tolist()
        require(vals == list(map(int, list(row.values())[2:])), "sign changes")
    for name, col in [("P", 1), ("Q", 4)]:
        rank = pd.Series(abs(grid[ids, col]), index=pd.to_datetime(times[ids], unit="ms", utc=True))
        window = rank.rolling("120D", closed="both")
        earlier = window.count().to_numpy(np.int64)-1
        ge = window.rank(ascending=False, method="max").to_numpy(np.int64)-1
        t = times[ids]
        eligible = (t >= A) & (t+41*M <= np.where(t < B, B, E))
        send = np.where(eligible & (earlier >= 4096) & (ge < 150) & (rank.to_numpy() > 0))[0]
        checks, next_d = [], 0
        for i in send:
            if t[i] >= next_d:
                checks.append([t[i], *grid[ids[i], 1:5], earlier[i], ge[i]])
                next_d = t[i]+60*M
        require(np.array_equal(checks, calls.loc[calls.clock == name, ["d", "p", "u", "c", "q", "n", "ge"]]),
                ("rolling calls", name))
    sizes = []
    cut = [stamp(period(j)) for j in range(2023*12+11, 2026*12+12, 6)]
    for a, b, fit, cmp in zip(cut[:-1], cut[1:], models, read(DIR/"training.csv"), strict=True):
        train = ids[(times[ids] >= a-541*D) & (times[ids]+36*M <= a-D)]
        valid = p[grid[train, 0, None]+np.arange(1, 37), 4].min(axis=1) > 0
        train = train[valid]
        y = labels(p, grid[train, 0]+1)
        alterations = np.count_nonzero((original[train, 2:4] != grid[train, 2:4]).any(axis=1))
        require([a, len(train), len(train), len(train), alterations, 1] == list(map(int, cmp.values()))
                and fit["training_sha256"] == digest(np.column_stack([times[train], y]))
                and fit["positives"] == y.sum(axis=0).tolist() and fit["n"] == len(train)
                and (fit["start"], fit["stop"]) == (a, b) and
                (a-times[train[-1]])//M-36 == fit["gap_min"] >= 1440, "training block")
        target = calls[calls.d.between(a, b-1)]
        X = vector(p, grid[train])
        Z = vector(p, grid[(target.h-S)//(5*M)])
        for tag, width, k in [("First", 15, 0), ("Close", 15, 2), ("Base", 10, 0)]:
            z, _, _ = refit(X[:, :width], y[:, k:k+2], Z[:, :width], fit["fits"][tag])
            require(np.array_equal(z, target["z_"+tag]) and np.array_equal(np.sign(z), target[tag]), tag)
        sizes.append(len(y))
    return dict(raw_fit_rows=sizes, binary_models=6*len(sizes), score_checks=3*len(calls))


def verify_scores(prices, calls):
    groups = {"raw": calls, "candles": pd.read_csv(HERE/"lock/calls.csv")}
    events = episodes(prices[0])
    q = pd.read_csv(DIR/"scores/prices.csv.gz")
    require(len(q) == 2*len(calls) and not q.duplicated(["d", "minutes", "clock"]).any()
            and q.minutes.isin([2, 5]).all(), "all receipt rows")
    for row in q.itertuples(index=False):
        check_path(prices, row, events)
    comparison = pd.read_csv(DIR/"scores/comparison.csv")
    keys = ["window", "clock", "minutes", "rule", "version", "side"]
    require(not comparison.duplicated(keys).any() and len(comparison) == 144, "summary cells")
    for name, frame in groups.items():
        terms = q.drop(columns=["Base", "Close", "First", "block"]).merge(
            frame, on=["clock", "d", "window", "month"], validate="many_to_one")
        require(len(terms) == len(q), "receipt predictions")
        if name == "raw":
            require(np.array_equal(terms[["First", "Base", "Close", "block"]],
                                   q[["First", "Base", "Close", "block"]]), "source predictions")
        # Extra diagnostic heads are outside the raw substitution protocol.
        ledger = accum(terms.assign(prior_block=0, CloseBase=0))["summary"]
        for r in comparison[comparison.version == name].itertuples(index=False):
            a = ledger[r.clock, r.window, r.minutes, r.rule, r.side]
            require(a["n"] > 0 and all(a[k] == getattr(r, k) for k in TALLY), "source counts")
            for k in FINANCE:
                require(agree(a[k]/a["priced"], getattr(r, k)), ("source costs", k))
            for k, (n, d) in RATIOS.items():
                require(agree(a[n]/a[d] if a[d] else None, getattr(r, k)), ("source rate", k))
            n = a["both"]+a["unknown"]
            d = a["resolved"]+n
            require(agree(a["first_ok"]/d, r.first_low) and agree((a["first_ok"]+n)/d, r.first_high),
                    "first bounds")
            require(agree(len(events[r.window])-a["wave"] if r.side == "all" else None, r.missed),
                    "episode counts")
    return dict(prices=len(q), summary_rows=len(comparison))


def run(folder, ticks, bars, flow, variant, target):
    prices = data(bars)
    old = np.load(flow/"grid.npy", allow_pickle=False)
    other = np.load(variant, allow_pickle=False)
    m = json.loads((DIR/"models.json").read_text())
    require(digest(other) == m["grid"] and digest(old) ==
            json.loads((HERE/"inputs/grid.json").read_text())["sha256"], "grid digest")
    calls = pd.read_csv(DIR/"calls.csv")
    inputs = reconstruct(folder, ticks, old, other)
    models = calls_and_fits(prices[0], old, other, calls, m["blocks"])
    scores = verify_scores(prices, calls)
    write(target, dict(**inputs, **models, **scores, errors=0))


if __name__ == "__main__":
    run(*map(Path, sys.argv[1:]))
