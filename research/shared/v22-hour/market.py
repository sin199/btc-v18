"""Strict OHLC and timestamp checks for V22-07. Everything here is offline."""
from collections import Counter
import csv
from dataclasses import dataclass, replace
import gzip
from hashlib import sha256
import io
import json
from math import isfinite

from collect import F, H, M, SOURCES, endpoint, jobs


@dataclass(frozen=True, slots=True)
class Bar:
    px: tuple
    # None: quantity not applicable or malformed. An explicit zero is distinct.
    btc: float | None = None
    usdt: float | None = None

    @property
    def positive(self):
        return self.btc is not None and self.btc > 0


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def write_table(path, columns, rows):
    with path.open("xb") as raw:
        dst = (gzip.GzipFile(filename="", mode="wb", fileobj=raw, mtime=0)
               if path.suffix == ".gz" else raw)
        with io.TextIOWrapper(dst, encoding="utf-8", newline="") as handle:
            w = csv.writer(handle, lineterminator="\n")
            w.writerow(columns.split())
            w.writerows(rows)


def write_json(path, obj):
    with path.open("x") as f:
        json.dump(obj, f, sort_keys=True, indent=2, allow_nan=False)
        f.write("\n")


def decode(r, trade):
    if len(r) != (9 if trade else 6) or r[-1] != "1":
        return None
    try:
        o, h, l, c = map(float, r[1:5])
        if not (0 < l <= min(o, c) <= max(o, c) <= h and isfinite(h)):
            return None
        if trade:
            n, btc, usdt = map(float, r[5:8])
            if n == btc == usdt == 0:
                return Bar((o, h, l, c), 0., 0.)
            if all(isfinite(x) and x > 0 for x in (n, btc, usdt)):
                return Bar((o, h, l, c), btc, usdt)
        return Bar((o, h, l, c))
    except (TypeError, ValueError):
        return None


def read(archive, window):
    slots = {k: [None]*((window.end-window.begin)//(size*M))
             for k, (_, _, size) in SOURCES.items()}
    allowed = {endpoint(k, b, (b-a)//(SOURCES[k][2]*M)): (k, a, b)
               for k, a, b, _ in jobs(None, [window])}
    seen, repeats, http = set(), set(), Counter()
    with gzip.open(archive, "rt") as f:
        for line in f:
            packet = json.loads(line)
            if packet["url"] not in allowed:
                continue
            k, a, b = allowed[packet["url"]]
            step = M*SOURCES[k][2]
            http[f"{k}_{packet['status']}"] += 1
            assert packet["start_ns"] <= packet["end_ns"]
            if packet["exit"] or packet["status"] != 200:
                continue
            body = packet["body"]
            assert sha256(body.encode()).hexdigest() == packet["sha256"]
            try:
                payload = json.loads(body)
            except ValueError:
                continue
            if payload.get("code") != "0":
                continue
            rows = payload["data"]
            if rows:
                low = min(int(r[0]) for r in rows)
                if low > a:
                    allowed[endpoint(k, low, (low-a)//step)] = (k, a, low)
            for r in rows:
                t = int(r[0])
                assert a <= t < b and t % step == 0
                i = (t-window.begin)//step
                if (k, i) in seen:
                    slots[k][i] = None
                    repeats.add((k, i))
                else:
                    slots[k][i] = decode(r, k not in ("index", "mark"))
                seen.add((k, i))
    issues = []
    for k, data in slots.items():
        for i, bar in enumerate(data):
            if (k, i) in repeats:
                why = "duplicate"
            elif (k, i) not in seen:
                why = "missing"
            elif bar is None:
                why = "invalid"
            elif k not in ("index", "mark") and not bar.positive:
                why = "zero" if bar.btc == 0 else "bad_quantity"
            else:
                continue
            issues.append((k, window.begin+i*M*SOURCES[k][2], why))
    return slots, dict(http), issues


def aggregate(bars):
    if not bars or None in bars:
        return None
    return (bars[0].px[0], max(b.px[1] for b in bars),
            min(b.px[2] for b in bars), bars[-1].px[3])


def reconcile(swap, minute):
    """Never overwrite raw minutes used for the separate exchange-hour cross-check."""
    confirmed = []
    labels = [x if x and x.positive else None for x in minute]
    mismatch = []
    for i, bar in enumerate(swap):
        if not bar or aggregate(minute[i*5:i*5+5]) != bar.px:
            labels[i*5:i*5+5] = [None]*5
            mismatch.append(i)
            confirmed.append(None)
        else:
            confirmed.append(bar if bar.positive else None)
    return confirmed, labels, mismatch


def hour(swap, raw, native):
    """Pair R and H without treating an unreported minute as a zero-trade minute."""
    assert len(swap) == 12 and len(raw) == 60
    r = aggregate(swap)
    if not native or not native.positive:
        return r, None, "unusable_native"
    o, hi, lo, c = native.px
    if not lo-1e-6 <= native.usdt/native.btc <= hi+1e-6:
        return r, None, "bad_vwap"
    if r:
        return ((r, native.px, "agree_5m") if r == native.px
                else (r, None, "conflict_5m"))
    if any(x is None or x.btc is None for x in raw):
        return None, None, "minute_gap"
    traded = [x for x in raw if x.positive]
    if not traded:
        return None, None, "empty_hour"
    if aggregate(traded) != native.px:
        return None, None, "conflict_1m"
    return None, native.px, "agree_1m"


def sources(data, swap):
    r, h, audit, masked, tampered = [], [], [], [], []
    for j, native in enumerate(data["hour"]):
        part = swap[j*12:j*12+12]
        raw = data["minute"][j*60:j*60+60]
        old, new, reason = hour(part, raw, native)
        r.append(old)
        h.append(new)
        # Each counterfactual is local to one hour, never compounded.
        hidden, alternative, why = hour([None]*12, raw, native)
        assert hidden is None
        masked.append(alternative)
        bad = None
        if native:
            o, high, low, close = native.px
            wrong = replace(native, px=(o, high+0.1, low, close))
            _, bad, _ = hour(part, raw, wrong)
        tampered.append(bad)
        audit.append((int(old is not None), int(new is not None), reason, why))
    return r, h, audit, masked, tampered
