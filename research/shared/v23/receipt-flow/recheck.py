"""RF01 独立账本核对。以冻结的选择为输入，不重训模型，不导入主程序。"""

import argparse
import csv
import gzip
import json
from bisect import bisect_left, bisect_right
from datetime import datetime, timezone
from decimal import Decimal
from itertools import product
from pathlib import Path

import numpy as np


def december(year):
    return int(datetime(year, 12, 1, tzinfo=timezone.utc).timestamp()) * 1000


MIN = 60_000
BEGIN, END = december(2024), december(2026)
LAGS = (2, 3, 5, 6)
SIDES = (-1, 1)
MONEY = ("gross", "funding", "net14", "net30")
TOLERANCE = Decimal("0.0000001")  # bp


def require(ok, msg):
    if not ok:
        raise ValueError(msg)


def rows(path):
    opener = gzip.open if path.suffix == ".gz" else open
    with opener(path, "rt", encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f, strict=True)
        names = reader.fieldnames
        require(names and len(set(names)) == len(names), f"{path.name}: bad header")
        for row in reader:
            require(None not in row and None not in row.values(),
                    f"{path.name}: malformed row {reader.line_num}")
            yield row


def compare(key, row, expected):
    for name, value in expected.items():
        s = row[name]
        if value is None:
            ok = s == ""
        elif isinstance(value, Decimal):
            ok = Decimal(s).is_finite() and abs(Decimal(s) - value) <= TOLERANCE
        else:
            ok = int(s) == value
        require(ok, f"{key} {name}: expected {value}, got {s!r}")


def choices(results):
    decisions = {}
    prev = BEGIN - 60 * MIN
    for row in rows(results / "decisions.csv"):
        t, side = int(row["t"]), int(row["side"])
        require(prev + 60 * MIN <= t < END and t % (5 * MIN) == 0,
                f"invalid date, grid or spacing at {t}")
        require(side in SIDES, f"invalid side at {t}")
        flags = {g: int(row[g]) for g in "FPS"}
        require(set(flags.values()) <= {0, 1}, f"invalid flags at {t}")
        decisions[t] = (side, {"A": 1, **flags})
        prev = t
    require(decisions, "empty decisions")
    return decisions


class Market:
    def __init__(self, bars, archive):
        perp = np.load(bars / "perp.npy", mmap_mode="r", allow_pickle=False)
        require(perp.shape == ((END - december(2021)) // MIN, 7), "perp shape")
        n = (END - december(2023)) // MIN
        self.bar = perp[-n:]
        with np.load(archive / "index_gap/rank-market/first.npz", allow_pickle=False) as raw:
            self.delay, self.price, count, suspect = (
                raw[k] for k in ("delay", "price", "count", "suspect"))
        for series in (self.delay, self.price, count, suspect):
            require(series.shape == (n,), "first trade shape")
        self.good = (suspect == 0) & (self.bar[:, 4] > 0)
        self.quoted = (self.good & (count > 0) & (self.delay < 10_000)
                       & (self.price > 0) & (self.price == self.bar[:, 0]))

        self.events, self.payments = [], []
        for row in rows(bars / "settlements.csv"):
            event = int(row["event_ms"])
            require(not self.events or event > self.events[-1], "funding order")
            self.events.append(event)
            self.payments.append(Decimal(row["mark"]) * Decimal(row["rate"]))

    def settle(self, t, side, lag):
        base = (t - december(2023)) // MIN
        i, j = base + lag, base + lag + 30
        entry = int(self.price[i]) if self.quoted[i] else 0
        exit_price = int(self.price[j]) if self.quoted[j] else 0
        result = dict(entry=entry, exit=exit_price, actual=0, fresh=0, first=-2, touch=0)
        result.update(dict.fromkeys(MONEY))
        if entry and exit_price:
            start = t + lag * MIN + int(self.delay[i])
            end = t + (lag + 30) * MIN + int(self.delay[j])
            # 左开右闭，mark 以美元计，首笔价格以美分计。
            a, b = bisect_right(self.events, start), bisect_right(self.events, end)
            paid = sum(self.payments[a:b], Decimal(0))
            scale = Decimal(side * 10_000) / entry
            gross = scale * (exit_price - entry)
            fee = scale * 100 * paid
            result.update(actual=(exit_price > entry) - (exit_price < entry),
                          gross=gross, funding=fee,
                          net14=gross - fee - 14, net30=gross - fee - 30)

        # 20 bp 等于 1/500。用整数比较，刚好到达也算触及。
        if self.good[base - 1:i].all():
            close = int(self.bar[base - 1, 3])
            result["fresh"] = int(all(
                int(high) * 500 < close * 501 and int(low) * 500 > close * 499
                for high, low in self.bar[base:i, 1:3]))
        if entry and self.good[i:j].all():
            result["first"] = -1
            for minute, (high, low) in enumerate(self.bar[i:j, 1:3]):
                up = int(high) * 500 >= entry * 501
                down = int(low) * 500 <= entry * 499
                if up or down:
                    result.update(first=minute, touch=int(up) - int(down))
                    break
        return result


def check_paths(results, market, decisions):
    paths = {}
    for row in rows(results / "paths.csv"):
        key = t, lag = int(row["t"]), int(row["lag"])
        require(t in decisions and lag in LAGS and key not in paths, f"unexpected path {key}")
        expected = market.settle(t, decisions[t][0], lag)
        compare(key, row, expected)
        paths[key] = expected
    require(len(paths) == len(decisions) * len(LAGS), "incomplete paths")
    return paths


def read_waves(archive):
    waves = {s: [] for s in SIDES}
    for row in rows(archive / "premium/market/waves.csv.gz"):
        when = int(row["touch"])
        if BEGIN <= when < END:
            waves[int(row["side"])].append(when)
    for times in waves.values():
        times.sort()
        require(times and len(set(times)) == len(times), "empty or duplicate wave touches")
    return waves


def summarize(key, decisions, paths, waves):
    group, lag, side = key
    count = sum(len(waves[s]) for s in SIDES if not side or s == side)
    captured = set()
    n = hits = first_hits = early_hits = 0
    nets = []
    for t, (direction, flags) in decisions.items():
        if not flags[group] or (side and direction != side):
            continue
        p = paths[t, lag]
        n += 1
        hits += p["actual"] == direction
        if p["touch"] == direction:
            first_hits += 1
            early_hits += p["first"] >= 5 and p["fresh"] == 1
        if p["net14"] is not None:
            nets.append(p["net14"])

        # 波段只按首触时间定位。用同向事件集合计数，避免重复。
        times = waves[direction]
        lo = bisect_left(times, t + (lag + 5) * MIN)
        hi = bisect_right(times, t + (lag + 30) * MIN)
        captured.update((direction, when) for when in times[lo:hi])
    mean = sum(nets) / len(nets) if nets else None
    return dict(n=n, hits=hits, first_hits=first_hits, early_hits=early_hits,
                waves=count, caught=len(captured), missed=count - len(captured),
                net14=mean, net30=mean - 16 if nets else None)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("bars", "archive", "results"):
        parser.add_argument(name, type=Path)
    args = parser.parse_args()
    decisions = choices(args.results)
    paths = check_paths(args.results, Market(args.bars, args.archive), decisions)
    waves = read_waves(args.archive)
    expected = set(product("APFS", LAGS, (0, *SIDES)))
    checked = 0
    for row in rows(args.results / "summary.csv"):
        key = row["group"], int(row["lag"]), int(row["side"])
        require(key in expected, f"duplicate or unexpected summary {key}")
        compare(key, row, summarize(key, decisions, paths, waves))
        expected.remove(key)
        checked += 1
    require(not expected, f"missing summaries {sorted(expected)}")
    print(json.dumps(dict(ok=True, decisions=len(decisions), paths=len(paths),
                          priced=sum(p["gross"] is not None for p in paths.values()),
                          waves=sum(map(len, waves.values())), summaries=checked),
                     sort_keys=True))


if __name__ == "__main__":
    main()
