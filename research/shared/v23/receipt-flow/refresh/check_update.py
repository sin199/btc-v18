"""RF02 独立复算。检查旧提醒、R/K 更新规则、两钟分侧汇总及原方向配对。"""

import argparse
import hashlib
import json
import sys
from bisect import bisect_left, bisect_right
from itertools import product
from pathlib import Path

RF01 = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RF01))
from recheck import MIN, Market, compare, read_waves, require, rows

MODELS = "ARDCHUBK"
LAGS = (7, 10)
SIDES = (0, 1, -1)


def read_calls(results):
    # 以 RF01 锁定的日期及原方向为准。g5、D、C、H 按已归档的预测读入。
    ref = RF01 / "results/decisions.csv"
    digest = hashlib.sha256(ref.read_bytes()).hexdigest()
    lock = [line.split() for line in (RF01 / "LOCK.sha256").read_text().splitlines()]
    require([digest, "results/decisions.csv"] in lock, "RF01 decisions changed")
    frozen = {int(r["t"]): int(r["side"]) for r in rows(ref)}
    calls = {}
    for row in rows(results / "calls.csv"):
        t, old, g5 = (int(row[name]) for name in ("t", "side", "g5"))
        require(t in frozen and frozen.pop(t) == old, f"unexpected or changed call at {t}")
        require(old in (-1, 1) and g5 in SIDES, f"invalid side at {t}")
        update = -old if g5 == -old else old
        keep = old if g5 == old else 0
        compare(t, row, dict(R=update, K=keep))
        controls = {m: int(row[m]) for m in "DCH"}
        require(set(controls.values()) <= {-1, 1}, f"invalid control at {t}")
        calls[t] = dict(A=old, R=update, K=keep, U=1, B=-1, **controls)
    require(calls and not frozen, "incomplete calls")
    return calls


def summary(key, calls, paths, waves):
    model, lag, side = key
    eligible = {d: events for d, events in waves.items() if not side or d == side}
    total = sum(map(len, eligible.values()))
    caught = set()
    n = hits = first_hits = early_hits = 0
    net14, net30 = [], []
    for t, pred in calls.items():
        direction = pred[model]
        if direction not in eligible:  # K 跳过项也在这里排除。
            continue
        p = paths[t, lag, direction]
        n += 1
        hits += direction == p["actual"]
        if direction == p["touch"]:
            first_hits += 1
            early_hits += p["fresh"] == 1 and p["first"] >= 5
        if p["net14"] is not None:
            net14.append(p["net14"])
            net30.append(p["net30"])

        events = eligible[direction]
        start = t + lag * MIN
        left = bisect_left(events, start + 5 * MIN)
        right = bisect_right(events, start + 30 * MIN)
        caught.update((direction, event) for event in events[left:right])
    return dict(n=n, hits=hits, first_hits=first_hits, early_hits=early_hits,
                waves=total, caught=len(caught), missed=total - len(caught),
                net14=sum(net14) / len(net14) if net14 else None,
                net30=sum(net30) / len(net30) if net30 else None)


def paired(key, calls, paths):
    lag, original = key
    changed = fixed = broken = 0
    for t, pred in calls.items():
        old, new = pred["A"], pred["R"]
        if old == new or (original and old != original):
            continue
        actual = paths[t, lag, old]["actual"]
        changed += 1
        # 平价和无法定价两边都算错，不计入改对或改错。
        fixed += actual == new
        broken += actual == old
    return dict(changed=changed, fixed=fixed, broken=broken)


def check_table(path, expected, key_of, recompute):
    remaining = set(expected)
    count = len(remaining)
    for row in rows(path):
        key = key_of(row)
        require(key in remaining, f"{path.name}: duplicate or unexpected {key}")
        compare(key, row, recompute(key))
        remaining.remove(key)
    require(not remaining, f"{path.name}: missing {sorted(remaining)}")
    return count


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("bars", "archive", "results"):
        parser.add_argument(name, type=Path)
    args = parser.parse_args()
    calls = read_calls(args.results)
    market = Market(args.bars, args.archive)
    waves = read_waves(args.archive)
    paths = {(t, lag, d): market.settle(t, d, lag)
             for t, lag, d in product(calls, LAGS, (-1, 1))}
    summaries = check_table(
        args.results / "summary.csv", product(MODELS, LAGS, SIDES),
        lambda r: (r["model"], int(r["lag"]), int(r["side"])),
        lambda key: summary(key, calls, paths, waves))
    pairs = check_table(
        args.results / "paired.csv", product(LAGS, SIDES),
        lambda r: (int(r["lag"]), int(r["original"])),
        lambda key: paired(key, calls, paths))
    print(json.dumps(dict(ok=True, calls=len(calls), summaries=summaries, paired=pairs,
                          changed=sum(p["A"] != p["R"] for p in calls.values()),
                          kept=sum(p["K"] != 0 for p in calls.values())),
                     sort_keys=True))


if __name__ == "__main__":
    main()
