"""Read-only V22-10 replay from original bytes, with optional GitHub push checks.

No collector, strategy, or reporting imports. Git commit dates do not prove
publication. Without --github this checks only the archived event evidence.
"""
import argparse
from collections import Counter
import csv
from datetime import datetime, timezone
from fractions import Fraction
import gzip
from hashlib import sha256
import json
from math import cos, exp, fsum, isclose, isfinite, log, pi, sin, sqrt
from pathlib import Path
import subprocess
from urllib.parse import urlencode, urlsplit, parse_qs

D = Path(__file__).resolve().parent
F, H, DAY, NS = 300_000, 3_600_000, 86_400_000, 1_000_000
FIRST = int(datetime(2026, 12, 21, 5, tzinfo=timezone.utc).timestamp()) * 1000
GRID = range(FIRST, FIRST + 56 * DAY, H)
PLAN = "4f21966b3aba5108ac80ea398a98c271a0845bc7"
MODEL = "c19c007c55dbdb6ed5cfbf5074ca7fd411aaa1c665678e97a2fcc71aff340d9f"
REF = "refs/heads/research/v22-depth-25c8726"
API = "https://www.okx.com/api/v5/"
SWAP = "BTC-USDT-SWAP"
MARKETS = {
    API + "market/books?instId=BTC-USDT-SWAP&sz=20": "book",
    API + "market/trades?instId=BTC-USDT-SWAP&limit=100": "flow",
    API + "public/open-interest?instType=SWAP&instId=BTC-USDT-SWAP": "oi",
    API + "market/index-tickers?instId=BTC-USDT": "index",
}
FORECAST = "pa pb a b alarm signal regime v delta flow basis oi_return mid_return".split()
SETTLEMENT = "entry exit hit_a hit_b net_a net_b".split()


def utc(ms):
    return datetime.fromtimestamp(ms // 1000, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def millis(s):
    d = datetime.fromisoformat(s.replace("Z", "+00:00"))
    assert d.tzinfo is not None
    return int(d.timestamp() * 1000)


def git(*args):
    return subprocess.check_output(["git", *args], text=True, cwd=D).strip()


def history():
    """Trace additions once, rejecting deletions, replacements and local edits."""
    assert git("rev-parse", "--is-shallow-repository") == "false"
    names = ("PLAN.md", "LOCK.sha256", "records")
    paths = {}
    rank = 0
    for line in git("log", "--relative", "--no-renames", "--name-status",
                    "--format=@%H %P", "--", *names).splitlines():
        if line.startswith("@"):
            head, parent = line[1:].split()
            rank -= 1
        elif line:
            kind, path = line.split("\t")
            assert kind == "A" and path not in paths, (kind, path)
            paths[path] = (head, parent, rank)
    assert not git("diff", "--name-only", "HEAD", "--", *names)
    assert paths["PLAN.md"][0] == PLAN
    if "LOCK.sha256" in paths:
        assert paths["PLAN.md"][2] < paths["LOCK.sha256"][2]
        locked = set()
        for line in (D / "LOCK.sha256").read_text().splitlines():
            digest, path = line.split(maxsplit=1)
            path = path.removeprefix("./")
            assert Path(path).name == path and path not in locked
            assert sha256((D / path).read_bytes()).hexdigest() == digest, path
            locked.add(path)
        assert {"PLAN.md", "model.json", "audit.py", "signals.py", "parsing.py"} <= locked
        ref = paths["LOCK.sha256"][0]
        assert not git("diff", "--name-only", ref, "--", *sorted(locked))
        assert not git("rev-list", "-1", ref+"..HEAD", "--", *sorted(locked))
    records = {str(p.relative_to(D)) for p in (D / "records").rglob("*") if p.is_file()}
    assert records == {k for k in paths if k.startswith("records/")}
    if records:
        assert "LOCK.sha256" in paths
        assert all(paths[k][2] > paths["LOCK.sha256"][2] for k in records)
    return paths


def check_server(paths, proofs):
    """Walk GitHub's opaque activity cursors, never treating dates as cursors."""
    expected = {}
    for key in ("PLAN.md", "LOCK.sha256"):
        if key in paths:
            commit, parent, _ = paths[key]
            event = dict(before=parent, after=commit, activity_type="push")
            if key == "PLAN.md":
                event.update(before="0"*40, activity_type="branch_creation",
                             id=55705283818, timestamp="2026-12-21T03:58:42Z")
            expected[commit] = event
    for event in proofs:
        assert event["after"] not in expected
        expected[event["after"]] = event
    seals = {}
    query = dict(ref=REF, per_page=100)
    seen = set()
    while expected:
        url = "https://api.github.com/repos/sin199/btc-v18/activity?" + urlencode(query)
        raw = subprocess.check_output(["curl", "-qfsS", "--max-time", "20",
                                       "-w", "\n%header{link}", url])
        data, link = raw.rsplit(b"\n", 1)
        reply = json.loads(data)
        assert isinstance(reply, list)
        for e in reply:
            if e["after"] not in expected:
                continue
            item = expected.pop(e["after"])
            assert e["ref"] == REF and e["id"]
            assert all(e[k] == v for k, v in item.items()), item["after"]
            if e["after"] in (PLAN, paths.get("LOCK.sha256", (None,))[0]):
                assert millis(e["timestamp"]) < FIRST - 240_000
                seals[e["after"]] = e["timestamp"]
        if not expected:
            break
        nxt = [part.split(">")[0].strip().lstrip("<") for part in link.decode().split(",")
               if 'rel="next"' in part]
        if not nxt:
            break
        cursor, = parse_qs(urlsplit(nxt[0]).query)["after"]
        assert cursor not in seen, "repeated GitHub activity cursor"
        seen.add(cursor)
        query["after"] = cursor
    assert not expected, ("missing server evidence", sorted(expected))
    if "LOCK.sha256" in paths:
        assert millis(seals[PLAN]) <= millis(seals[paths["LOCK.sha256"][0]])
    return seals


def eligible(requests, lo, hi, urls):
    """Audit timing, endpoint, sequence and digest before evaluating response content."""
    previous = -1
    for req in requests:
        start, end = req["start_ns"], req["end_ns"]
        assert type(start) is int and type(end) is int and previous <= start <= end
        previous = start
        assert req["url"] in urls
        assert req["status"] not in (401, 403, 451), "access was denied"
        if req["status"] != 200 or req["exit"] != 0:
            continue
        assert sha256(req["body"].encode()).hexdigest() == req["sha256"]
        if not lo * NS <= start <= end < hi * NS:
            continue
        try:
            doc = json.loads(req["body"])
            if doc["code"] == "0" and isinstance(doc["data"], list):
                yield urls[req["url"]], doc["data"], end
        except (ValueError, KeyError, TypeError):
            continue


def ms(value):
    if not isinstance(value, str) or not value.isascii() or str(int(value)) != value or int(value) <= 0:
        raise ValueError("bad epoch")
    return int(value)


def number(value):
    if not isinstance(value, str) or "_" in value:
        raise ValueError("bad quantity")
    n = float(value)
    if not (isfinite(n) and n > 0):
        raise ValueError("nonpositive value")
    return n


def imbalance(x, y):
    if not isfinite(x + y):
        raise ValueError("invalid sum")
    return (x - y) / (x + y)


def observation(kind, data):
    if kind == "flow":
        ids = set()
        volumes = {"buy": [], "sell": []}
        for trade in data:
            if trade["instId"] != SWAP or not isinstance(trade["tradeId"], str) or not trade["tradeId"]:
                raise ValueError("bad trade")
            number(trade["px"])
            ids.add(trade["tradeId"])
            volumes[trade["side"]].append(number(trade["sz"]))
        if len(ids) != 100 or len(data) != 100:
            raise ValueError("incomplete trades")
        return imbalance(fsum(volumes["buy"]), fsum(volumes["sell"]))
    row, = data
    if kind == "index":
        if row["instId"] != "BTC-USDT":
            raise ValueError("wrong index")
        return number(row["idxPx"])
    if kind == "oi":
        if row["instId"] != SWAP:
            raise ValueError("wrong contract")
        return number(row["oi"])
    if row.get("instId", SWAP) != SWAP:
        raise ValueError("wrong book")
    bids, asks = row["bids"], row["asks"]
    if not (len(bids) == len(asks) == 20):
        raise ValueError("expected 20 levels")
    levels = bids[::-1] + asks
    prices = [number(level[0]) for level in levels if isinstance(level, list)]
    if len(prices) != 40 or any(a >= b for a, b in zip(prices, prices[1:])):
        raise ValueError("unsorted or crossed book")
    depth = imbalance(fsum(number(r[1]) for r in bids), fsum(number(r[1]) for r in asks))
    mid = (prices[19] + prices[20]) / 2
    if not isfinite(mid):
        raise ValueError("bad mid")
    return depth, mid


def market(requests, lo):
    accepted = {}
    hi = lo + 60_000
    for kind, data, end in eligible(requests, lo, hi, MARKETS):
        if kind in accepted:
            continue
        try:
            stamp = max(ms(r["ts"]) for r in data)
            if lo <= stamp < hi and -1000 * NS <= end - stamp * NS <= 10_000 * NS:
                accepted[kind] = observation(kind, data)
        except (ValueError, KeyError, TypeError, IndexError, ArithmeticError):
            continue
    return accepted


def candles(t, requests, closing=False):
    cursor, n = (t + 7 * F, 6) if closing else (t, 288)
    hi = cursor + (DAY if closing else 180_000)
    url = API + f"market/candles?instId={SWAP}&bar=5m&after={cursor}&limit={n}"
    chosen = None
    for _, data, _ in eligible(requests, cursor, hi, {url: "candles"}):
        if chosen is not None:
            continue
        try:
            times = [ms(r[0]) for r in data if isinstance(r, list)]
            if len(set(times)) != len(data) or any(k % F or not cursor - n*F <= k < cursor for k in times):
                continue
            valid = {}
            for k, r in zip(times, data):
                if len(r) != 9 or r[8] != "1":
                    continue
                try:
                    o, h, low, c, _, _, _ = map(number, r[1:8])
                except ValueError:
                    continue
                if low <= o <= h and low <= c <= h:
                    valid[k] = r
            if closing and t+F in valid and t+6*F in valid:
                chosen = Fraction(valid[t+F][1]), Fraction(valid[t+6*F][4])
            if not closing and len(valid) >= 274 and all(t-i*F in valid for i in range(1, 13)):
                chosen = [tuple(map(float, valid[k][1:8])) for k in sorted(valid, reverse=True)]
        except (ValueError, KeyError, TypeError, IndexError, ArithmeticError):
            continue
    return chosen


def estimate(t, raw, model):
    """Scalar reconstruction. The newest confirmed candle is first."""
    first = market(raw["early"], t - 240_000)
    last = market(raw["late"], t - 75_000)
    day = candles(t, raw["bars"])
    if "book" not in first or "book" not in last or day is None:
        return None

    recent = day[:12]
    squares = [(10000 * log(r[3] / r[0])) ** 2 for r in day]
    short, long = fsum(squares[:12]) / 12, fsum(squares) / len(day)
    v = max(1., sqrt(3 * (short + long)))
    c = recent[0][3]
    inputs = [10000 * log(c / recent[j - 1][0]) / v for j in (1, 3, 6, 12)]
    for n in (1, 3, 6, 12):
        low, high = min(r[2] for r in recent[:n]), max(r[1] for r in recent[:n])
        inputs.append((2*c - high - low) / (high - low) if high > low else 0.)
    avg = fsum(r[5] for r in day) / len(day)
    length = fsum(abs(r[3] - r[0]) for r in recent)
    efficiency = (c - recent[-1][0]) / length if length else 0.
    angle = 2 * pi * (t % DAY) / DAY
    inputs.extend([log(v), .5 * log(max(short, 1.) / max(long, 1.)),
                   log(recent[0][5] / avg), log(fsum(r[5] for r in recent) / (12 * avg)),
                   efficiency, sin(angle), cos(angle)])
    coef = model["coef"][0]
    score = coef[0] + fsum(beta * min(5., max(-5., (val - mu) / sd))
                           for val, mu, sd, beta in zip(inputs, model["mu"], model["sd"], coef[1:], strict=True))
    d0, m0 = first["book"]
    d1, m1 = last["book"]
    pa, pb = [1 / (1 + exp(-x)) for x in (score, score + (d1 - d0) / 10)]
    a, b = [1 if p >= .5 else -1 for p in (pa, pb)]
    alarm = v * sqrt(2 / pi) >= 14
    regime = ("TREND" if abs(efficiency) >= .30 else "RANGE") + (
        "_EXPAND" if short >= long else "_CONTRACT")
    return dict(t=t, model=MODEL, pa=pa, pb=pb, a=a, b=b, v=v, delta=d1-d0, alarm=alarm,
                regime=regime, signal=b if alarm and max(pb, 1-pb) >= .55 else 0,
                mid_return=10000*(m1/m0-1), flow=last.get("flow"),
                basis=10000*(m1 / last["index"] - 1) if "index" in last else None,
                oi_return=10000*(last["oi"] / first["oi"] - 1)
                if "oi" in last and "oi" in first else None)


def verify_prediction(result, forecast, row):
    for key, value in result.items():
        recorded = forecast[key]
        if isinstance(value, float):
            assert isclose(recorded, value, abs_tol=1e-10, rel_tol=1e-11), (key, recorded, value)
        else:
            assert type(recorded) is type(value) and recorded == value, (key, recorded, value)
        if key in FORECAST:
            assert row[key] == ("" if recorded is None else str(recorded)), key


def settlement(t, result, row, prices, counts):
    entry, exit_ = prices
    assert (Fraction(row["entry"]), Fraction(row["exit"])) == prices
    move = exit_ / entry - 1
    counts["scored"] += 1
    counts["flat"] += not move
    counts["up"] += move > 0
    counts["down"] += move < 0
    for key in ("a", "b"):
        gross = result[key] * move
        hit = int(gross > 0)
        net = 10000 * gross - 7 * (2 + move)
        assert row["hit_" + key] == str(hit)
        reported = Fraction(row["net_" + key])
        assert isclose(float(reported), float(net), rel_tol=1e-12, abs_tol=1e-11), (t, key)
        assert (reported > 0) == (net > 0)
        counts[key + "_hits"] += hit
        counts[key + "_positive"] += net > 0
        confidence = max(result["p" + key], 1 - result["p" + key])
        if result["alarm"] and confidence >= .55:
            counts[key + "_active"] += 1
            counts[key + "_active_hits"] += hit
            counts[key + "_active_positive"] += net > 0
    if move and result["a"] != result["b"]:
        counts["corrected" if result["b"] * move > 0 else "broken"] += 1


def read(path):
    raw = (D / path).read_bytes()
    return json.loads(gzip.decompress(raw) if path.endswith(".gz") else raw)


def check_slot(t, row, asof, model, paths, events, counts):
    assert row["t"] == str(t) and row["utc"] == utc(t)
    root = "records/" + utc(t)[:10] + "/" + utc(t)[11:13] + "/"
    inp, pred, proof, close = [root + name for name in
                              ("input.json.gz", "forecast.json", "proof.json", "close.json.gz")]
    if row["state"] != "SCORED":
        assert not any(row[x] for x in SETTLEMENT)
    if proof not in paths:
        assert not row["sha"] and not row["pushed"]
    if pred not in paths:
        assert close not in paths and proof not in paths
        assert all(not row[x] for x in FORECAST)
        assert row["state"] == ("FUTURE" if asof < t else "OPEN" if asof < t+F else "MISSING")
        if inp in paths:
            assert t <= asof and estimate(t, read(inp), model) is None
        return

    commit, parent, rank = paths[pred]
    assert paths[inp] == paths[pred] and asof >= t
    raw = read(inp)
    result = estimate(t, raw, model)
    assert result is not None
    verify_prediction(result, read(pred), row)
    if proof not in paths:
        assert row["state"] == "UNVERIFIED" and close not in paths
        return

    receipt = read(proof)
    e = receipt["event"]
    assert paths[proof][2] > rank and e["id"]
    assert (e["before"], e["after"], receipt["commit"]) == (parent, commit, commit)
    assert e["ref"] == REF and e["activity_type"] == "push"
    assert row["pushed"] == e["timestamp"] and row["sha"] == commit
    events.append(e)
    pushed = millis(e["timestamp"])
    assert pushed <= asof + 1000
    if not t <= pushed < t + F:
        assert row["state"] == "LATE" and close not in paths
        return
    # The Activity API reports the server push time in whole seconds.
    assert all(q["end_ns"] < (pushed + 1000) * NS for batch in raw.values() for q in batch)
    counts["timely"] += 1
    if asof < t + 7*F:
        assert row["state"] == "PENDING" and close not in paths
        return
    if close not in paths:
        assert row["state"] == "NO_PRICE"
        return

    assert paths[close][2] >= paths[proof][2]
    attempts = read(close)
    assert all(q["end_ns"] < (asof + 1) * NS for q in attempts)
    prices = candles(t, attempts, closing=True)
    if prices is None:
        assert asof >= t + 7*F + DAY and row["state"] == "NO_PRICE"
        return
    assert row["state"] == "SCORED"
    settlement(t, result, row, prices, counts)


def audit(online=False):
    if not __debug__:
        raise RuntimeError("audit requires assertions")
    paths = history()
    assert sha256((D / "model.json").read_bytes()).hexdigest() == MODEL
    model = read("model.json")
    asof = read("asof.json")
    with (D / "ledger.csv").open(encoding="utf-8", newline="") as csv_file:
        reader = csv.DictReader(csv_file)
        assert reader.fieldnames == ["t", "utc", "state", *FORECAST, *SETTLEMENT, "pushed", "sha"]
        rows = list(reader)
    assert len(rows) == len(GRID)
    events, counts = [], Counter()
    valid_paths = {"PLAN.md", "LOCK.sha256"}
    for t, row in zip(GRID, rows):
        root = "records/" + utc(t)[:10] + "/" + utc(t)[11:13] + "/"
        valid_paths.update(root + name for name in
                           ("input.json.gz", "forecast.json", "proof.json", "close.json.gz"))
        try:
            assert None not in row
            check_slot(t, row, asof["ms"], model, paths, events, counts)
        except Exception as exc:
            raise RuntimeError(f"audit failed at {utc(t)}") from exc
    assert set(paths) <= valid_paths, set(paths) - valid_paths
    assert len(events) == len({e["id"] for e in events}) == len({e["after"] for e in events})
    states = Counter(r["state"] for r in rows)
    assert states == asof["counts"]
    assert counts["b_hits"] - counts["a_hits"] == counts["corrected"] - counts["broken"]
    finished = (asof["ms"] >= GRID[-1] + 7*F + DAY or
                (asof["ms"] >= GRID.stop and not any(states[k] for k in ("PENDING", "UNVERIFIED", "NO_PRICE"))))
    assert asof["final"] is finished
    seals = check_server(paths, events) if online else None
    print(json.dumps(dict(states=states, counts=counts, seals=seals,
                          receipts=len(events), rechecked_online=len(events) if online else None),
                     sort_keys=True))


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--github", action="store_true", help="also verify public GitHub activity online")
    audit(cli.parse_args().github)
