"""Rebuild dollar data from original pages, compare Binance spot archives, refit with sklearn.
This implementation neither loads the five-minute dollar array nor calls the forecast implementation.
"""
from decimal import Decimal
import csv
import gzip
from hashlib import sha256
import json
from pathlib import Path
import sys
from zipfile import ZipFile

import numpy as np
import pandas as pd

from margin_clock.audit_lock import (BLOCKS, ORIGIN, MINUTE, independent_prices, factors, refit, require)

ROOT = Path(__file__).resolve().parent.parent
HERE = ROOT/"usd_spot"
T0 = int(ORIGIN)//1000
GROUPS = [(0, ["USD", "FX", "Local", "Raw", "Match"]), (5, ["Slow"]), (10080, ["Week"])]


def csv_rows(filename):
    with filename.open() as f:
        return list(csv.DictReader(f))


def exchange(cache):
    arrays = {a: [[], []] for a in ("BTC", "USDT")}
    end = dict(BTC=1653868800, USDT=1653868800)
    pages = csv_rows(HERE/"source/pages.csv")
    for part in pages:
        asset, start, stop = part["asset"], int(part["first"]), int(part["stop"])
        require(start == end[asset] and (stop-start) % 300 == 0, "contiguous requests")
        end[asset] = stop
        with gzip.open(cache/f"{asset}-{start}-{stop}.json.gz") as f:
            data = f.read()
        require(sha256(data).hexdigest() == part["raw"] and len(data) == int(part["bytes"]), "raw page")
        reply = json.loads(data)["data"]
        require(reply["pair"] == f"{asset}/USD", "pair")
        seen = set()
        stamps, closes = arrays[asset]
        grid = np.zeros(((stop-start)//300, 2), dtype="<i8")
        for row in reply["ohlc"]:
            t = int(row["timestamp"])
            require(start <= t < stop and t % 300 == 0 and t not in seen, "epoch")
            seen.add(t)
            c = Decimal(row["close"])
            v = Decimal(row["volume"])
            q = int(10**8*c)
            require(q == c*10**8 and c > 0 and v >= 0, "candles")
            grid[(t-start)//300] = [q, int(v != 0)]
            if v > 0:
                stamps.append((t+300-T0)//60)
                closes.append(q)
        require(len(seen) == int(part["observed"]) and grid[:, 1].sum() == int(part["active"])
                and sha256(grid.tobytes()).hexdigest() == part["canonical"], "normalized page")
    require(end == dict(BTC=1796083200, USDT=1796083200), "last page")
    series = [pd.Series(q, index=t) for t, q in arrays.values()]
    require(all(x.index.is_monotonic_increasing and x.index.is_unique for x in series), "ordered")
    return series, dict(pages=len(pages), btc_active=len(series[0]), fx_active=len(series[1]))


def spot(prices, months):
    pins = [r for r in csv_rows(ROOT/"sources.csv") if r["tag"] == "spot" and r["month"] >= "2021-12"]
    require(len(pins) == 60, "spot months")
    c = np.zeros(len(prices), np.int64)
    volume = np.zeros(len(prices), np.int64)
    previous, rows, short = -1, 0, 0
    for pin in pins:
        filename = months/f"spot-{pin['month']}.zip"
        sig = Path(str(filename)+".CHECKSUM").read_text().split()[0]
        require(sig == sha256(filename.read_bytes()).hexdigest() == pin["sha256"], "spot digest")
        with ZipFile(filename) as z, z.open("BTCUSDT-1m-"+pin["month"]+".csv") as stream:
            for raw in stream:
                fields = raw.split(b",", 7)
                unit = 1000 if int(fields[0]) >= 10**15 else 1
                index, offset = divmod(int(fields[0])-unit*int(ORIGIN), MINUTE*unit)
                require(previous < index < len(prices) and offset == 0, "spot order")
                previous = index
                rows += 1
                if int(fields[6])+1 != int(fields[0])+MINUTE*unit:
                    short += 1
                    continue
                close = Decimal(fields[4].decode())*100
                qty = Decimal(fields[5].decode())*10**8
                require(int(close) == close and int(qty) == qty, "spot units")
                c[index], volume[index] = int(close), int(qty)
    good = (volume > 0)
    require(np.array_equal(good, prices[:, 4] > 0) and np.array_equal(prices[good, 3], c[good])
            and np.array_equal(prices[good, 4], volume[good]), "spot values")
    return dict(spot_zips=len(pins), spot_rows=rows, spot_partial=short, spot_active=int(good.sum()))


def join(venues, days, p, s, lag):
    btc, fx = venues
    good = np.ones(len(days), bool)
    fields, offsets = [], []
    # No carry for BTC. Only genuinely traded FX observations, within an inclusive 30 minute tolerance.
    end = days-lag
    end = end-np.where(end % 5, end % 5, 5)
    for n in [0, 15, 60]:
        h = end-n
        b = btc.reindex(h, fill_value=0).to_numpy()
        j = fx.index.get_indexer(h, method="pad", tolerance=30)
        q = np.where(j < 0, 0, fx.to_numpy()[j])
        age = np.where(j < 0, -1, h-fx.index.to_numpy()[j])
        valid = (s[h-1, 4] > 0) & (p[h-1, 4] > 0)
        good &= (b > 0) & (q > 0) & valid
        fields.append((b, q, s[h-1, 3], p[h-1, 3]))
        offsets.append((int(ORIGIN)+h*MINUTE, b, q, age, valid))
    b, q, a, c = (v.astype(float)[:, good] for v in np.stack(fields, axis=1))
    raw = np.log((b/1e8)/(c/100))
    adj = np.log(b/q/(c/100))
    value = {"Raw": raw, "FX": np.log(1e8/q), "USD": adj, "Slow": adj, "Week": adj, "Local": np.log(a/c)}
    x = {tag: np.vstack((v[0], v[0]-v[1], v[0]-v[2])).T * 1e4 for tag, v in value.items()}
    x["Match"] = np.empty((good.sum(), 0))
    return good, x, offsets


def cases(p, m, quiet, k):
    j = int((k-ORIGIN)//MINUTE)
    # Every position measurement and BTC exposure minute must have been observable.
    r = np.arange(j-541*1440, j-1440-36+1, 5)
    valid = np.lib.stride_tricks.sliding_window_view((m >= 0).all(axis=1), 61)[r-65].all(axis=1)
    mature = np.lib.stride_tricks.sliding_window_view(p[:, 4] > 0, 34)[r+2].all(axis=1)
    idx = r[valid & quiet[r-1] & mature]
    require(idx[-1]+36 <= j-1440, "unmatured")
    d1 = np.sign(p[idx+32, 0]-p[idx+2, 0])
    d2 = np.sign(p[idx+35, 0]-p[idx+5, 0])
    y = np.column_stack((np.minimum(d1, d2) == 1, np.maximum(d1, d2) == -1))
    return idx, y


def review(bars, margin, months, cache, lock, output):
    venues, summary = exchange(cache)
    p, s, m = [np.load(h, mmap_mode="r", allow_pickle=False) for h in
               (bars/"perp.npy", bars/"spot.npy", margin/"positions.npy")]
    summary.update(spot(s, months))
    x, quiet = independent_prices(p)
    specs = json.loads((lock/"models.json").read_text())
    trainlog = pd.read_csv(lock/"training.csv").set_index(["block", "lag"])
    calls = pd.read_csv(lock/"calls.csv")
    slots = pd.read_csv(ROOT/"receipt_path/lock/calls.csv")
    pd.testing.assert_frame_equal(slots, calls[slots.columns], check_exact=True)
    prices = pd.read_csv(lock/"quotes.csv.gz").set_index(["lag", "ago", "d"]).sort_index()
    base = pd.read_csv(lock/"base.csv.gz").set_index("d")
    audited, scores, max_err, max_delta = 0, 0, 0., 0
    for k, stop, spec in zip(BLOCKS[:-1], BLOCKS[1:], specs["blocks"], strict=True):
        require(k == spec["block"], "block")
        c = calls[calls.d.between(k, stop-1)]
        test = (c.d.to_numpy()-ORIGIN)//MINUTE
        train, y = cases(p, m, quiet, k)
        a, b = (factors(m, x, z, 5) for z in (train, test))
        np.testing.assert_allclose(base.loc[c.d].to_numpy(), b, rtol=1e-11, atol=1e-9)
        fits = [("X", a, y, b, np.ones(len(test), bool)), ("B", a[:, :9], y, b[:, :9], np.ones(len(test), bool))]
        for lag, tags in GROUPS:
            i, f, _ = join(venues, train, p, s, lag)
            j, v, points = join(venues, test, p, s, lag)
            require(np.array_equal(j, c[f"source_{lag}"]), "fallback")
            record = trainlog.loc[(k, lag)]
            digest = np.column_stack((ORIGIN+MINUTE*train[i], y[i])).astype("<i8")
            require(sha256(digest.tobytes()).hexdigest() == record.cases and
                    record.n == i.sum() and record.usable == j.sum() and record.base == len(i)
                    and record.gap_minutes == (k-ORIGIN)//MINUTE-36-train[i][-1], "training support")
            for n, (edge, btc, fx, age, valid) in zip([0, 15, 60], points, strict=True):
                r = prices.loc[(lag, n)].loc[c.d]
                for f1, f2 in [(edge, r.edge), (btc, r.btc*r.btc_ok), (fx, r.fx), (age, r.fx_age),
                               (valid, r.local_ok), (s[(edge-ORIGIN)//MINUTE-1, 3], r.spot),
                               (p[(edge-ORIGIN)//MINUTE-1, 3], r.perp), (j, r.use)]:
                    require(np.array_equal(f1, f2), ("asof", k, lag, n))
                audited += len(r)
            for tag in tags:
                fits.append((tag, np.column_stack((a[i], f[tag])), y[i], np.column_stack((b[j], v[tag])), j))
        for name, z, target, pred, active in fits:
            signed, err = refit(z, target, pred, spec["fits"][name])
            sc = c.score_X.to_numpy().copy()
            sc[active] = signed
            delta = np.abs(sc-c["score_"+name].to_numpy())
            require(np.array_equal(np.sign(sc), c[name]) and delta.max() <= 1, (k, name, delta.max()))
            max_err, max_delta = max(max_err, *err), max(max_delta, int(delta.max()))
            scores += len(sc)
        print(k, len(train), len(c), "checked", flush=True)
    require(scores == 9*1084 and audited == 9*1084, "coverage")
    summary.update(edges=audited, forecasts=scores, heads=2*9*6, max_score_units=max_delta,
                   max_coefficient_error=max_err, sign_differences=0)
    with output.open("x") as f:
        print(json.dumps(summary, indent=2, sort_keys=True), file=f)
    print(summary)


if __name__ == "__main__":
    review(*map(Path, sys.argv[1:]))
