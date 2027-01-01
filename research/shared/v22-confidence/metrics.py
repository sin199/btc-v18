"""Independent V22 score reconstruction from every due ledger slot, including gaps.

No network, file I/O, original model, collector or scorecard imports. The caller
verifies publication, prices and final time before enabling final statistics.
"""
from collections import Counter
from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal
from fractions import Fraction
from math import comb, fsum, isclose, isfinite


CALENDARS = {"09": ("2026-12-19T17:00:00Z", 672), "10": ("2026-12-21T05:00:00Z", 1344)}
UNSCORED = {"MISSING", "UNVERIFIED", "LATE", "PENDING", "NO_PRICE"}
ZERO = Fraction(0)


@dataclass(frozen=True)
class Observation:
    p: float
    side: int
    change: Fraction       # Unsigned position, signed change in price, in bp.
    cost: Fraction
    active: bool

    @property
    def hit(self):
        return int(self.side * self.change > 0)

    @property
    def net(self):
        return self.side * self.change - self.cost


def _flag(value):
    if str(value) not in ("True", "False", "1", "0"):
        raise ValueError("invalid boolean")
    return str(value) in ("True", "1")


def _check(condition, row, issue):
    if not condition:
        raise ValueError(f"{row['utc']} {issue}")


def _read(study, row):
    entry, end = (Fraction(Decimal(row[k])) for k in ("entry", "exit"))
    _check(entry > 0 and end > 0, row, "nonpositive price")
    ratio = end / entry
    change, fee = (ratio - 1) * 10000, 7 * (1 + ratio)
    bets = []
    for key in (("",) if study == "09" else ("a", "b")):
        p, side = float(row["p" + key]), int(row[key or "side"])
        _check(0 <= p <= 1 and side == (1 if p >= .5 else -1), row, "probability/side mismatch")
        if study == "09":
            active = row["gate"] == "SIGNAL"
        else:
            active = _flag(row["alarm"]) and max(p, 1 - p) >= .55
        bet = Observation(p, side, change, fee, active)
        recorded = float(row["net_" + key if key else "bp"])
        _check(isfinite(recorded) and (recorded > 0) == (bet.net > 0)
               and (recorded == 0) == (bet.net == 0)
               and isclose(recorded, float(bet.net), rel_tol=1e-13, abs_tol=1e-12),
               row, "net bp mismatch")
        _check(bet.hit == int(row["hit_" + key if key else "hit"]), row, "hit mismatch")
        bets.append(bet)
    if study == "09":
        for k, expected in (("up", end > entry), ("down", end < entry),
                            ("flat", end == entry), ("win", bets[0].net > 0)):
            _check(int(row[k]) == expected, row, k + " mismatch")
    else:
        b = bets[1]
        _check(int(row["signal"]) == (b.side if b.active else 0), row, "signal mismatch")
    return tuple(bets)


def _ratio(x, y):
    return float(x / y) if y else None


def _auc(ups, downs):
    # Direct up/down comparisons, half credit for ties. At most 451,584 pairs.
    return _ratio(sum((p > q) + .5 * (p == q) for p in ups for q in downs),
                  len(ups) * len(downs))


def _score(bets, due=None):
    n = len(bets)
    hits = sum(b.hit for b in bets)
    nets = [b.net for b in bets]
    wins = sum(x > 0 for x in nets)
    profit = sum((x for x in nets if x > 0), ZERO)
    loss = -sum((x for x in nets if x < 0), ZERO)
    pf = _ratio(profit, loss) if loss else ("inf" if profit else None)
    costs = sum((b.cost for b in bets), ZERO)
    ups = [b.p for b in bets if b.change > 0]
    downs = [b.p for b in bets if b.change < 0]
    nonflat = len(ups) + len(downs)
    errors = [(1 - p)**2 for p in ups] + [p**2 for p in downs]
    confidence = _ratio(fsum(max(b.p, 1-b.p) for b in bets), n)
    return dict(
        n=n, hits=hits, hit_rate=_ratio(hits, n), wins=wins, win_rate=_ratio(wins, n),
        long_n=sum(b.side > 0 for b in bets), short_n=sum(b.side < 0 for b in bets),
        long_hits=sum(b.hit for b in bets if b.side > 0),
        short_hits=sum(b.hit for b in bets if b.side < 0),
        mean_bp=_ratio(profit - loss, n), mean_gross_bp=_ratio(profit - loss + costs, n),
        mean_cost_bp=_ratio(costs, n), pf=pf,
        nonflat=nonflat, brier=_ratio(fsum(errors), nonflat), auc=_auc(ups, downs),
        mean_p=_ratio(fsum(ups + downs), nonflat), up_rate=_ratio(len(ups), nonflat),
        confidence=confidence, confidence_gap=confidence - hits/n if n else None,
        bounds=[hits/due, (hits + due - n)/due] if due else None,
    )


def _pairing(pairs, due):
    corrected = sum(b.hit > a.hit for a, b in pairs)
    broken = sum(a.hit > b.hit for a, b in pairs)
    change, missing = corrected - broken, due - len(pairs)
    return dict(
        corrected=corrected, broken=broken, disagreements=corrected + broken,
        difference=_ratio(change, len(pairs)),
        bounds=[(change-missing)/due, (change+missing)/due] if due else None,
        both=sum(a.active and b.active for a, b in pairs),
        only_a=sum(a.active and not b.active for a, b in pairs),
        only_b=sum(b.active and not a.active for a, b in pairs),
        changed_active=sum(a.side != b.side and (a.active or b.active) for a, b in pairs),
    )


def _interval(samples):
    """Linear interpolation at 1/40 and 39/40 of the sorted range."""
    n = len(samples)
    bounds = None
    if n >= 9900:
        samples.sort()
        bounds = []
        for q in (1, 39):
            i, remainder = divmod(q * (n-1), 40)
            bounds.append(samples[i] + (samples[i+1]-samples[i]) * remainder/40)
    return dict(valid=n, bounds=bounds)


def _intervals(study, grid):
    # Use NumPy for the frozen integer stream only. Precompute each possible
    # week by slicing the hourly calendar, including missing-hour placeholders.
    from numpy.random import default_rng
    days = len(grid) // 24
    circle = grid + grid[:6*24]
    names = ("hit", "win", "j_hit", "j_win") if study == "09" else ("difference", "hit", "signal_net")
    weeks = []
    for start in range(0, len(grid), 24):
        records = [r for r in circle[start:start+168] if r]
        active = [r[-1] for r in records if r[-1].active]
        n, m = len(records), len(active)
        hits = sum(r[-1].hit for r in records)
        if study == "09":
            week = [(hits, n), (sum(a.net > 0 for a, in records), n),
                    (sum(b.hit for b in active), m), (sum(b.net > 0 for b in active), m)]
        else:
            week = [(hits - sum(a.hit for a, b in records), n), (hits, n),
                    (float(sum((b.net for b in active), ZERO)), m)]
        weeks.append(week)
    samples = {key: [] for key in names}
    draws = default_rng(2200 + int(study)).integers(days, size=(10000, days // 7)).tolist()
    for draw in draws:
        blocks = [weeks[d] for d in draw]
        for key, values in zip(names, zip(*blocks)):
            numerators, denominators = zip(*values)
            total = sum(denominators)
            if total:
                samples[key].append(fsum(numerators)/total)
    return {key: _interval(values) for key, values in samples.items()}


def _decision(eligible, passed):
    return ("PASS" if passed else "FAIL") if eligible else "INSUFFICIENT"


def _verdict(result, grid):
    study = result["study"]
    ci = _intervals(study, grid)
    baseline = max(result["up"], result["down"])
    n = result["scored"]
    if study == "09":
        h = result["hourly"]["A"]["hits"]
        # Complement the exact lower tail in integer arithmetic. Missing = miss.
        trials = len(grid)
        all_cases = 2**trials
        tail = Fraction(all_cases - sum(comb(trials, k) for k in range(h)), all_cases)
        decision = _decision(100*n >= 95*trials, tail < Fraction(1, 20) and h > baseline)
        j = result["signals"]["J+"]["n"]
        return dict(direction=decision, economic=None, p_value=float(tail), intervals=ci,
                    jplus="INSUFFICIENT" if j < 50 else "DESCRIPTIVE")
    b, s = result["hourly"]["B"], result["signals"]["B"]
    diff = ci["difference"]["bounds"]
    net = ci["signal_net"]["bounds"]
    enough = (n >= 1277 and result["pairing"]["disagreements"] >= 100
              and b["auc"] is not None and diff and ci["hit"]["bounds"])
    direction = _decision(enough, enough and diff[0] > 0 and 20*b["hits"] >= 11*n
                          and b["auc"] >= .55 and b["hits"] > baseline)
    eligible = s["n"] >= 200 and net and s["pf"] is not None
    pf_ok = s["pf"] == "inf" or (s["pf"] is not None and s["pf"] >= 1.2)
    economic = _decision(eligible, eligible and net[0] > 0 and 20*s["hits"] >= 11*s["n"] and pf_ok)
    return dict(direction=direction, economic=economic, intervals=ci)


def summarize(study, rows, final=False):
    """Return JSON-compatible metrics. Rates and bounds are fractions, not percent.

    Probability metrics exclude ties. Confidence is mean probability assigned
    to the predicted direction on all scored slots, including flat misses.
    Its gap is predicted confidence minus observed directional accuracy.
    """
    start, planned = CALENDARS[study]
    first = datetime.fromisoformat(start.replace("Z", "+00:00"))
    rows = list(rows)
    due = len(rows)
    if due > planned or (final and due != planned):
        raise ValueError("wrong number of due slots for requested stage")
    grid, timestamps = [], []
    for i, row in enumerate(rows):
        _check(row["utc"] == (first + timedelta(hours=i)).strftime("%Y-%m-%dT%H:%M:%SZ"),
               row, "missing, repeated or disordered slot")
        if row["state"] == "SCORED":
            grid.append(_read(study, row))
            timestamps.append(row["utc"])
        else:
            _check(row["state"] in UNSCORED, row, "unexpected due state")
            _check(not any(row.get(k) not in (None, "") for k in (
                "entry", "exit", "hit", "win", "bp", "up", "down", "flat",
                "hit_a", "hit_b", "net_a", "net_b")), row, "unscored row has results")
            grid.append(None)
    pairs = [r for r in grid if r]
    n = len(pairs)
    up = sum(r[0].change > 0 for r in pairs)
    down = sum(r[0].change < 0 for r in pairs)
    result = dict(study=study, start_utc=start, last_utc=rows[-1]["utc"] if due else None,
                  first_scored_utc=timestamps[0] if n else None, last_scored_utc=timestamps[-1] if n else None,
                  due=due, planned=planned, states=dict(Counter(row["state"] for row in rows)),
                  scored=n, missing=due-n, coverage=_ratio(n, due), up=up, down=down, flat=n-up-down,
                  hourly={}, signals={}, final=None)
    for i, name in enumerate("A" if study == "09" else "AB"):
        bets = [r[i] for r in pairs]
        result["hourly"][name] = _score(bets, due)
        selected = [b for b in bets if b.active]
        result["signals"]["J+" if study == "09" else name] = _score(selected)
    if study == "10":
        result["pairing"] = _pairing(pairs, due)
        alarms = [_flag(row["alarm"]) for row in rows if row["state"] == "SCORED"]
        targets = [abs(a.change) >= 14 for a, b in pairs]
        detected = sum(a and t for a, t in zip(alarms, targets))
        result["alarm"] = dict(n=sum(alarms), target=sum(targets), detected=detected,
                               recall=_ratio(detected, sum(targets)),
                               false_share=_ratio(sum(alarms)-detected, sum(alarms)))
    if final:
        result["final"] = _verdict(result, grid)
    return result
