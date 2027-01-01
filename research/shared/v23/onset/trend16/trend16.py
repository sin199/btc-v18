"""Offline diagnostic for V16 Trend openings. Freeze decisions before scoring."""
import argparse
import csv
import hashlib
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
STEP = 300_000
FROM, START, SPLIT = 1614556800000, 1640995200000, 1765843200000
RANGES = {
    "history": (START, SPLIT),
    "reference": (SPLIT + 800 * 12 * STEP, SPLIT + 365 * 288 * STEP),
}
DELAY, MIN, MAX = 1, 3, 72  # five-minute bars
BACK, DAY, KEEP = 24, 288, 12
LEFT, RIGHT = DELAY + MAX, DAY + KEEP
SOURCES = {
    "signals.csv": "d6681948df2a2d7650b64b1834f380122fd3f677168254485eee58177fe9424c",
    "candles.npz": "ef57e742b924c2949e284b42f0ea8e6c2ef301ffd5a743ebebe827061c5cf42a",
    "binance.bin": "b6459caaea1f3a2dd162b1b13cc083129e080229901d9a81e201bd9b0fa3ee5f",
}


def checked(path):
    if hashlib.sha256(path.read_bytes()).hexdigest() != SOURCES[path.name]:
        raise ValueError(f"Source changed: {path}")
    return path


def utc(t):
    return datetime.fromtimestamp(t // 1000, timezone.utc).strftime("%Y-%m-%dT%H:%MZ")


def write(path, rows):
    with path.open("w", newline="", encoding="utf-8") as f:
        out = csv.DictWriter(f, rows[0], lineterminator="\n")
        out.writeheader()
        out.writerows(rows)


def extract(source):
    rows = []
    with checked(source / "results/signals.csv").open(encoding="utf-8") as f:
        for r in csv.DictReader(f):
            if r["model"] != "Trend":
                continue
            sample, t, s = r["sample"], int(r["t"]), int(r["s"])
            start, end = RANGES[sample]
            if not (start <= t < end and t % (3 * STEP) == 0 and s in (-1, 1)):
                raise ValueError("Invalid V16 opening")
            rows.append(dict(sample=sample, t=t, decision=utc(t), arrival=utc(t + STEP * DELAY),
                             side=s, trigger=r["trigger"]))
    if len({r["t"] for r in rows}) != len(rows):
        raise ValueError("Duplicate V16 opening")
    return sorted(rows, key=lambda r: r["t"])


def tape(source, sample):
    import numpy as np
    start, end = RANGES[sample]
    if sample == "history":
        with np.load(checked(source / "inputs/candles.npz")) as bank:
            origin, raw = FROM, bank["perp"][:, 3:5]
    else:
        quotes = np.fromfile(checked(source.parents[1] / "binance.bin"), "<f8").reshape(-1, 10)
        np.testing.assert_array_equal(quotes[:, 0], np.arange(SPLIT, end, STEP))
        origin, raw = SPLIT, quotes[:, 4:6]
    # Slot zero is the close at 'start', including the preceding warm-up bar.
    raw = raw[(start - origin) // STEP - 1:]
    if len(raw) != (end - start) // STEP + 1 or not np.isfinite(raw).all():
        raise ValueError("Incomplete tape")
    cents = np.rint(raw[:, 0] * 100)
    np.testing.assert_allclose(cents, raw[:, 0] * 100, rtol=0, atol=1e-6)
    if min(cents) <= 0 or min(raw[:, 1]) < 0:
        raise ValueError("Invalid tape")
    return cents.astype(int).tolist(), (raw[:, 1] == 0).tolist()


def find_events(prices, zeros):
    # One shared lockout for both sides. A later tie at the pivot price is allowed.
    events, until, dropped = [], -1, 0
    for i in range(LEFT, len(prices) - RIGHT):
        if any(zeros[i - LEFT:i + RIGHT + 1]):
            dropped += 1
            continue
        if i <= until:
            continue
        p, past = prices[i], prices[i - BACK:i]
        side = 1 if p < min(past) else -1 if p > max(past) else 0
        if not side:
            continue
        for j in range(i + 1, i + DAY + 1):
            move = side * (prices[j] - p)
            if move < 0:
                break
            if move * 100 >= 2 * p:
                if side * (prices[j + KEEP] - p) * 1000 >= 14 * p:
                    events.append((i, j, side))
                    until = j + KEEP
                break  # the first 2% crossing is final, even on a failed hold
    return events, dropped


def pair(events, alerts):
    """Assign once, in time order. Direction cannot affect assignment."""
    used, pairs = set(), {}
    for i, _, _ in events:
        for a in sorted(alerts):
            if MIN <= i - a <= MAX and a not in used:
                used.add(a)
                pairs[a] = ("early", i)
                break
    for i, j, _ in events:
        for a in sorted(alerts):
            if i <= a < j and a not in used:
                used.add(a)
                pairs[a] = ("follow", i)
    return pairs


def score(source, sample, locked):
    start, _ = RANGES[sample]
    stamp = lambda i: utc(start + i * STEP)
    prices, zeros = tape(source, sample)
    events, dropped = find_events(prices, zeros)
    alerts, skip = {}, {}
    for row in locked:
        if row["sample"] != sample:
            continue
        t = (row["t"] - start) // STEP
        a = t + DELAY
        if a + MAX + RIGHT >= len(prices):
            skip[a] = "boundary"
        elif any(zeros[t:a + MAX + RIGHT + 1]):
            skip[a] = "zero_volume"
        alerts[a] = row
    eligible = alerts.keys() - skip.keys()
    pairs = pair(events, eligible)
    truth = {i: side for i, j, side in events}
    ledger, waves = [], []
    for a, r in alerts.items():
        kind, i = pairs.get(a, (skip.get(a, "unmatched"), None))
        ledger.append(dict(**r, kind=kind, pivot=stamp(i) if i is not None else "",
                           lead_min=(i - a) * 5 if i is not None else "",
                           correct=int(r["side"] == truth[i]) if i is not None else ""))
    for i, j, side in events:
        a = next((k for k, v in pairs.items() if v == ("early", i)), None)
        waves.append(dict(sample=sample, pivot=stamp(i), side=side, hit=stamp(j), check=stamp(j + KEEP),
                          pivot_cents=prices[i], hit_cents=prices[j], check_cents=prices[j + KEEP],
                          arrival=stamp(a) if a is not None else "",
                          called=alerts[a]["side"] if a is not None else ""))
    early = [r for r in ledger if r["kind"] == "early"]
    follow = [r for r in ledger if r["kind"] == "follow"]
    hits = sum(r["correct"] for r in early)
    stats = dict(sample=sample, first_pivot=stamp(LEFT), last_pivot=stamp(len(prices) - RIGHT - 1),
                 zero_pivot_slots=dropped, all_signals=len(alerts), eligible=len(eligible),
                 boundary=list(skip.values()).count("boundary"), zero_volume=list(skip.values()).count("zero_volume"),
                 events=len(waves), early_correct=hits, early_wrong=len(early) - hits,
                 missed=len(waves) - len(early), follow_correct=sum(r["correct"] for r in follow),
                 follow_wrong=sum(1 - r["correct"] for r in follow), unmatched=len(eligible) - len(pairs),
                 precision=f"{hits / len(eligible):.6f}" if eligible else "",
                 recall=f"{hits / len(waves):.6f}" if waves else "")
    for name, s in (("up", 1), ("down", -1)):
        stats[name + "_events"] = sum(w["side"] == s for w in waves)
        stats[name + "_correct"] = sum(w["side"] == s == w["called"] for w in waves)
    return stats, ledger, waves


def main():
    p = argparse.ArgumentParser()
    p.add_argument("mode", choices=("freeze", "score"))
    p.add_argument("--source", type=Path, default=HERE.parents[2] / "v21-trend")
    p.add_argument("--out", type=Path, required=True)
    args = p.parse_args()
    rows = extract(args.source.resolve())
    args.out.mkdir(parents=True, exist_ok=True)
    if args.mode == "freeze":
        write(args.out / "locked.csv", rows)
        return
    with (HERE / "locked.csv").open(encoding="utf-8") as f:
        if list(csv.DictReader(f)) != [{k: str(v) for k, v in r.items()} for r in rows]:
            raise ValueError("Frozen signals do not match source")
    summary, ledger, waves = [], [], []
    for sample in RANGES:
        stats, calls, points = score(args.source.resolve(), sample, rows)
        summary.append(stats)
        ledger.extend(calls)
        waves.extend(points)
    for name, data in (("summary", summary), ("alerts", ledger), ("events", waves)):
        write(args.out / (name + ".csv"), data)


if __name__ == "__main__":
    main()
