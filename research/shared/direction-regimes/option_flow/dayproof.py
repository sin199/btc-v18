"""Fresh, outcome-independent sample of public Binance transaction-day archives."""
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
import sys

import numpy as np
import pandas as pd

from quarter_flow.bucket import fetch
from quarter_flow.prints import verified
from usd_spot.pulse.precision.extract import extract
from .common import FIRST, D, HERE, Q, ROOT, M, DAY, ensure, verify, write_json, write_rows

BARS_ORIGIN = 1638316800000
PRINT_ORIGIN = 1701388800000


def sample():
    x = pd.read_csv(Q/"lock/calls.csv", usecols=["clock", "d", "month"])
    x = x[(x.d >= FIRST) & (x.d < D) & (x.clock == "P")]
    first = x.sort_values("d").drop_duplicates("month")
    ensure(len(first) == 24, "P months")
    y = pd.read_csv(Q/"paths/prices.csv.gz")
    y = y.loc[(y.d >= FIRST) & (y.d < D) & (y.clock != "Old")]
    check = y[(y.minutes >= 7) & ((y["flags"] != 0) | (y.pre_bad != 0) | (y.post_bad != 0) |
                                    y.state.isin(["unknown", "both"]))]
    times = sorted(set(first.d) | set(check.d))
    paths = y[y.d.isin(times)].drop_duplicates(["d", "minutes"]).sort_values(["d", "minutes"])
    ensure(len(paths) == len(times)*4, "four lags")
    exact = pd.read_csv(Q/"exact/times.csv.gz").drop_duplicates(["d", "minutes"])
    keys = ["d", "minutes", "before_exact", "first_exact", "side_exact", "full5"]
    paths = paths.merge(exact[keys], how="left", on=["d", "minutes"], validate="1:1")
    return paths, len(check)


def raw_days(cache, exe, bars, times):
    schedule = sorted({int(t+k*M) for t in times for k in range(-1, 41)})
    data = pd.DataFrame({"start": schedule})
    data["date"] = pd.to_datetime(data.start, unit="ms", utc=True).dt.strftime("%Y-%m-%d")
    data["minute"] = data.start % DAY // M
    market = ROOT/"index_gap"
    dates = pd.read_csv(market/"rank-days.csv").merge(pd.read_csv(market/"rank-lock/days.csv"),
              on=["date", "sha256"], validate="1:1").set_index("date", drop=False)
    prices = np.load(bars/"perp.npy", allow_pickle=False, mmap_mode="r")
    with np.load(market/"rank-market/first.npz", allow_pickle=False) as z:
        start_price, delay, count, flag = (z[k] for k in ("price", "delay", "count", "suspect"))
    records, minutes, by_start = [], [], {}
    cache.mkdir(parents=True, exist_ok=True)
    for day, work in data.groupby("date", sort=True):
        item = dates.loc[day]
        tag = sha256((item.sha256+str(work.start.tolist())).encode()).hexdigest()
        target = cache/f"{day}-{tag}.npz"
        if not target.exists():
            with TemporaryDirectory(dir=cache) as tmp:
                fetch(Path(tmp), item)
                extract(item, work, target, exe, [Path(tmp)])
        tape = verified(target)
        ensure(np.unique(tape[:, 1]//M*M).tolist() == work.start.tolist(), "roster")
        for t in work.start:
            u, v = np.searchsorted(tape[:, 1], [t, t+M])
            q = tape[u:v]
            j = (t-PRINT_ORIGIN)//M
            i = (t-BARS_ORIGIN)//M
            ohlc = list(map(int, (q[0, 2], q[:, 2].max(), q[:, 2].min(), q[-1, 2])))
            ensure((len(q), q[0, 1], q[0, 2]) == (count[j], t+int(delay[j]), start_price[j]), "raw open")
            match = ohlc == prices[i, :4].tolist() and len(q) == prices[i, 6]
            ensure(match or flag[j], "unflagged bar discrepancy")
            by_start[t] = q
            minutes.append(dict(start=t, records=len(q), first_ms=q[0, 1], last_ms=q[-1, 1],
                           open=ohlc[0], high=ohlc[1], low=ohlc[2], close=ohlc[3],
                           candle_agrees=int(match), sha256=sha256(q.tobytes()).hexdigest()))
        records.append(dict(date=day, bytes=item.bytes, records=item.records, sha256=item.sha256,
                            day_grid=item.verified, sampled_minutes=len(work), selected=len(tape),
                            sample_sha256=sha256(tape.tobytes()).hexdigest()))
        print(day, "accepted", len(tape), flush=True)
    return records, minutes, by_start


def first(trades, price):
    hits = np.flatnonzero(500*np.abs(trades[:, 2]-price) >= price)
    if not len(hits):
        return 0, 0
    q = trades[hits[0]]
    return int(q[1]), int(np.sign(q[2]-price))


def inspect(w, tape):
    r, d = w.received, w.d
    entry, end = tape[r][0], tape[r+30*M][0]
    ensure((entry[1], entry[2], end[1], end[2]) == (w.entry_ms, w.entry, w.end_ms, w.end), "prices")
    before, _ = first(np.concatenate([tape[m] for m in range(d, r, M)]), tape[d-M][-1, 2])
    when, side = first(np.concatenate([tape[m] for m in range(r, r+30*M, M)]), w.entry)
    pre = (before-d)//M if before else -1
    hit = (when-r)//M if when else -1
    full5 = int(when >= w.entry_ms+5*M)
    if w.minutes in (2, 5):
        ensure((pre, hit, side, full5) == (w.before_exact, w.first_exact, w.side_exact, w.full5),
               "raw chronology")
    elif w.state in ("single", "untouched") and not w.pre_bad:
        ensure((pre, hit, side) == (w.before, w.first, w.touch_side), "stress chronology")
    return dict(d=d, lag=w.minutes, entry_ms=w.entry_ms, entry=w.entry, end_ms=w.end_ms, end=w.end,
                before_ms=before, first_touch_ms=when, side=side, at_least_5m=full5)


def run(bars, cache, exe, dest):
    verify("ORIGIN", "CAPTURE")
    ensure(not cache.resolve().is_relative_to(HERE.parents[3]), "cache in checkout")
    data, stress_flags = sample()
    days, minutes, tape = raw_days(cache, exe.resolve(strict=True), bars, sorted(set(data.d)))
    audit = [inspect(row, tape) for row in data.itertuples(index=False)]
    total = dict(days=len(days), bytes=sum(int(x["bytes"]) for x in days),
                 trades_in_archives=sum(int(x["records"]) for x in days),
                 months=24, additional_flagged_stress_paths=stress_flags, minutes=len(minutes),
                 discrepancies_with_bars=sum(1-x["candle_agrees"] for x in minutes),
                 checked_trades=sum(x["records"] for x in minutes), paths=len(audit), errors=0)
    dest.mkdir()
    write_rows(dest/"days.csv", days)
    write_rows(dest/"minutes.csv.gz", minutes)
    write_rows(dest/"sample.csv", audit)
    write_json(dest/"proof.json", total)
    print(total)


if __name__ == "__main__":
    run(*map(Path, sys.argv[1:]))
