"""LC01 独立复算。只读锁定去留、历史行情和待核对的报表。"""
import argparse
import csv
import gzip
import hashlib
import json
from bisect import bisect_right
from datetime import datetime, timezone
from decimal import Decimal
from itertools import product
from pathlib import Path

import numpy as np


def utc(year, month=12):
    return int(datetime(year, month, 1, tzinfo=timezone.utc).timestamp()) * 1000


MIN = 60_000
ORIGIN, START, END = utc(2023), utc(2024), utc(2026)
CUTS = sorted(utc(y, m) for y in range(2023, 2027)
              for m in (3, 6, 9, 12) if ORIGIN <= utc(y, m) <= END)
LAGS, SIDES = (2, 5), (-1, 1)
MONEY = ("gross", "funding", "net14", "net30")
HASHES = {
    "perp.npy": "4d377a1a0f8f8ae09cd4c144b419ad7413f9542fdbc63d942d1a5c46ff542d35",
    "first.npz": "c81bcad34e5e2f091786015a864c15d7b5ecdc1c4c798f00f804600fe103b520",
    "settlements.csv": "dd04e9310ef431e6487224628ad6ba4d8fa902b47357dae689378abd0935c25b",
    "waves.csv.gz": "1f07fcab75be048e239158d54891fa56e0f2a2e63af33b1d4c5ecd0d17c5178d",
}


def require(ok, msg):
    if not ok:
        raise ValueError(msg)


def checked(path):
    with path.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    require(digest == HASHES[path.name], f"source mismatch {path.name}")
    return path


def rows(path):
    opener = gzip.open if path.suffix == ".gz" else open
    with opener(path, "rt", encoding="utf-8", newline="") as stream:
        reader = csv.DictReader(stream, strict=True)
        names = reader.fieldnames
        require(names and len(names) == len(set(names)), f"header {path.name}")
        for row in reader:
            require(None not in row and None not in row.values(),
                    f"{path.name} malformed row {reader.line_num}")
            yield row


def compare(key, row, expected):
    for name, value in expected.items():
        s = row[name]
        if value is None:
            ok = s == ""
        elif isinstance(value, str):
            ok = s == value
        elif isinstance(value, Decimal):
            amount = Decimal(s)
            ok = amount.is_finite() and abs(amount - value) <= Decimal("1e-8")
        else:
            ok = int(s) == value
        require(ok, f"{key} {name} expected {value}, got {s!r}")


def selection(out):
    calls = {}
    prev = START - 60 * MIN
    for r in rows(out / "calls.csv"):
        t, side, k = (int(r[col]) for col in ("t", "side", "block"))
        require(prev + 60 * MIN <= t < END and t % (5 * MIN) == 0, f"call time {t}")
        require(side in SIDES and k == bisect_right(CUTS, t) - 1, f"side or block {t}")
        require(t < CUTS[k + 1] - 60 * MIN, f"quarter end {t}")
        flags = {g: int(r[g]) for g in "LVS"}
        require(set(flags.values()) <= {0, 1}, f"flags {t}")
        calls[t] = (side, {"A": 1, **flags})
        prev = t
    require(len(calls) == 4042, "candidate count")
    return calls


def crosses(high, low, price):
    # 20 bp = 1/500。最小价差以整数美分向上取整，等号算触及。
    step = (price + 499) // 500
    return int(high) >= price + step, int(low) <= price - step


class Market:
    def __init__(self, bars, arc):
        perp = np.load(checked(bars / "perp.npy"), mmap_mode="r", allow_pickle=False)
        require(perp.shape == ((END - utc(2021)) // MIN, 7), "perp shape")
        n = (END - ORIGIN) // MIN
        self.bar = perp[-n:]
        path = checked(arc / "index_gap/rank-market/first.npz")
        with np.load(path, allow_pickle=False) as f:
            self.delay, self.price, count, suspect = (
                f[name] for name in ("delay", "price", "count", "suspect"))
        for x in (self.delay, self.price, count, suspect):
            require(x.shape == (n,), "trade shape")
        self.good = (suspect == 0) & (self.bar[:, 4] > 0)
        self.first = (self.good & (count > 0) & (self.price > 0)
                      & (self.delay >= 0) & (self.delay < MIN)
                      & (self.price == self.bar[:, 0]))
        self.events, self.payments = [], []
        for r in rows(checked(bars / "settlements.csv")):
            event = int(r["event_ms"])
            require(not self.events or self.events[-1] < event, "funding order")
            self.events.append(event)
            self.payments.append(Decimal(r["mark"]) * Decimal(r["rate"]))

    def quote(self, i):
        return int(self.price[i]) if self.first[i] and self.delay[i] < 10_000 else 0

    def timing(self, i, minute, entry):
        # 以起点首笔为零。第 5 分钟首笔不受进出场 10 秒报价条件限制。
        if minute != 5:
            return (minute > 5, minute > 5)
        k = i + 5
        if not self.first[k]:
            return False, True
        if self.delay[k] >= self.delay[i]:
            return True, True
        already = any(crosses(self.price[k], self.price[k], entry))
        return False, not already

    def settle(self, t, side, lag):
        base = (t - ORIGIN) // MIN
        i, j = base + lag, base + lag + 30
        entry, end = self.quote(i), self.quote(j)
        actual = fresh = touch = events = 0
        minute = -2
        money = dict.fromkeys(MONEY)
        if entry and end:
            actual = (end > entry) - (end < entry)
            # 资金费按两端实际首笔时刻左开右闭。标记价单位为美元。
            a, b = (bisect_right(self.events, ORIGIN + k * MIN + int(self.delay[k]))
                    for k in (i, j))
            events = b - a
            paid = sum(self.payments[a:b], Decimal(0))
            scale = Decimal(side * 10_000) / entry
            gross = scale * (end - entry)
            funding = scale * 100 * paid
            money.update(gross=gross, funding=funding,
                         net14=gross - funding - 14, net30=gross - funding - 30)
        if self.good[base-1:i].all():
            close = int(self.bar[base-1, 3])
            fresh = int(not any(any(crosses(h, l, close)) for h, l in self.bar[base:i, 1:3]))
        if entry and self.good[i:j].all():
            minute = -1
            for k in range(i, j):
                up, down = crosses(*self.bar[k, 1:3], entry)
                if up or down:
                    minute, touch = k - i, int(up) - int(down)
                    break
        lo, hi = self.timing(i, minute, entry)
        eligible = fresh and actual == touch == side
        timing = "none" if minute < 0 else "early"
        if hi:
            timing = "confirmed" if lo else "uncertain"
        return dict(entry=entry, exit=end, entry_ms=int(self.delay[i]), exit_ms=int(self.delay[j]),
                    actual=actual, fresh=fresh, first=minute, touch=touch, events=events,
                    timing=timing, strict=int(eligible and lo), possible=int(eligible and hi), **money)


def verify_paths(out, calls, market):
    paths = {}
    for row in rows(out / "paths.csv"):
        t, lag = int(row["t"]), int(row["lag"])
        require(t in calls and lag in LAGS, f"unexpected path {(t, lag)}")
        side = calls[t][0]
        key = t, side, lag
        require(key not in paths, f"duplicate path {key}")
        p = market.settle(*key)
        compare(key, row, {"side": side, **p})
        paths[key] = p
    require(len(paths) == len(calls) * len(LAGS), "missing paths")
    return paths


def read_waves(arc):
    waves = {}
    for row in rows(checked(arc / "premium/market/waves.csv.gz")):
        when = int(row["touch"])
        if START <= when < END:
            anchor, side = int(row["anchor"]), int(row["side"])
            require(when not in waves and side in SIDES, f"invalid wave {when}")
            require(when % MIN == 0 and 5 * MIN <= when - anchor < 30 * MIN,
                    f"wave timing {when}")
            waves[when] = (anchor, side)
    require(len(waves) == 10314, "wave count")
    return waves


def coverage(selected, waves, lag, side):
    # 逐波段向前找最近的合格 R。按波段方向分侧，提醒方向不预筛。
    receipts = [t + lag * MIN for t, _ in selected]
    caught = late = wrong = silent = 0
    for when, (anchor, direction) in waves.items():
        if side and direction != side:
            continue
        k = bisect_right(receipts, when - 5 * MIN) - 1
        if k < 0 or receipts[k] <= when - 30 * MIN:
            silent += 1
        elif selected[k][1] != direction:
            wrong += 1
        else:
            caught += 1
            late += receipts[k] > anchor
    return dict(waves=caught + wrong + silent, caught=caught, late=late,
                wrong=wrong, silent=silent)


def summary(key, calls, paths, waves):
    model, lag, side = key
    selected = [(t, direction) for t, (direction, flags) in calls.items() if flags[model]]
    alerts = [(t, d) for t, d in selected if not side or d == side]
    current = [paths[t, d, lag] for t, d in alerts]
    priced = [p for p in current if p["gross"] is not None]
    means = {col: sum(p[col] for p in priced) / len(priced) if priced else None
             for col in MONEY}
    return dict(
        n=len(alerts),
        hits=sum(paths[t, d, lag]["actual"] == d for t, d in alerts),
        first_hits=sum(paths[t, d, lag]["touch"] == d for t, d in alerts),
        strict=sum(p["strict"] for p in current),
        possible=sum(p["possible"] for p in current),
        joint=sum(all(paths[t, d, h]["strict"] for h in LAGS) for t, d in alerts),
        joint_upper=sum(all(paths[t, d, h]["possible"] for h in LAGS) for t, d in alerts),
        both=sum(all(paths[t, d, h]["actual"] == d for h in LAGS) for t, d in alerts),
        unique_touch=sum(p["touch"] != 0 for p in current),
        timeout=sum(p["first"] == -1 for p in current),
        unknown=sum(p["first"] == -2 for p in current),
        double=sum(p["first"] >= 0 and p["touch"] == 0 for p in current),
        fresh=sum(p["fresh"] for p in current),
        early=sum(p["timing"] == "early" for p in current),
        uncertain=sum(p["timing"] == "uncertain" for p in current),
        priced=len(priced), events=sum(p["events"] for p in current),
        **means, **coverage(selected, waves, lag, side))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("bars", "arc", "out"):
        parser.add_argument(name, type=Path)
    args = parser.parse_args()
    calls = selection(args.out)
    paths = verify_paths(args.out, calls, Market(args.bars, args.arc))
    waves = read_waves(args.arc)
    pending = set(product("ALVS", LAGS, (0, *SIDES)))
    n = len(pending)
    for row in rows(args.out / "summary.csv"):
        key = (row["model"], int(row["lag"]), int(row["side"]))
        require(key in pending, f"duplicate or unexpected summary {key}")
        compare(key, row, summary(key, calls, paths, waves))
        pending.remove(key)
    require(not pending, f"missing summaries {sorted(pending)}")
    print(json.dumps(dict(ok=True, calls=len(calls), paths=len(paths), summaries=n,
                          priced=sum(p["gross"] is not None for p in paths.values()),
                          events=sum(p["events"] for p in paths.values()),
                          fifth_minute=sum(p["first"] == 5 for p in paths.values()),
                          waves=len(waves)), sort_keys=True))


if __name__ == "__main__":
    main()
