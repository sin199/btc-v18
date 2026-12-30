"""First-move denominators, matched forecasts, funding, wave misses and paired month blocks."""
import numpy as np
import pandas as pd

from .common import ROOT, M, SPLITS, ensure
from .model import RULES

SIDES = {"all": 0, "long": 1, "short": -1}
COMPARATORS = tuple(k for k in RULES if k != "Flow")
SEED = 30122621
REPS = 20_000


def ratio(n, d):
    return float(n/d) if d else ""


def total(mask):
    return int(np.count_nonzero(mask))


def mean(values):
    return float(np.mean(values)) if len(values) else ""


def summary(panel, name, side=0):
    pred = panel[name].to_numpy(dtype=np.int64)
    issued = pred == side if side else pred != 0
    sign = pred[issued]
    n = len(sign)
    take = lambda col: panel[col].to_numpy()[issued]
    touch, end, fresh = take("side"), take("actual"), take("ready") == 1
    hit, close = touch == sign, end == sign
    resolved = total(touch)
    gross = sign*take("move")
    paid = sign*take("expense")
    notional = take("turns")
    ready_count = total(fresh)
    a = dict(roster=len(panel), sent=n, long_n=total(sign == 1), short_n=total(sign == -1),
             resolved=resolved, no_touch=n-resolved, unknown=0,
             first_right=total(hit), first_wrong=resolved-total(hit), first_rate=ratio(total(hit), resolved),
             first_per_sent=ratio(total(hit), n), first_per_roster=ratio(total(hit), len(panel)),
             before=total(take("pre") >= 0),
             too_fast=total((touch != 0) & (take("full_five") == 0)),
             ready=ready_count, ready_right=total(fresh & hit), ready_rate=ratio(total(fresh & hit), ready_count),
             strict=total(fresh & hit & close), reversals=total(touch*end == -1),
             won_then_reversed=total(hit & (end == -sign)), flat=total(end == 0),
             end_right=total(close), end_rate=ratio(total(close), n), funding_cross=total(take("event")),
             gross_bp=mean(gross), funding_paid_bp=mean(paid),
             net7_bp=mean(gross-paid-7*notional), net15_bp=mean(gross-paid-15*notional))
    for k in (1, 5, 15):
        correct = total(take(f"dir_{k}") == sign)
        a.update({f"right_{k}": correct, f"rate_{k}": ratio(correct, n),
                  f"missing_{k}": total(take(f"mark_{k}") == 0)})
    return a


def pair(pred, base, target, endpoint=False):
    """One roster. A zero sign never earns a point, even for zero target."""
    mask = np.ones(len(target), dtype=bool) if endpoint else target != 0
    x, y = (pred == target) & (pred != 0), (base == target) & (base != 0)
    n = total(mask)
    return dict(n=n, different=total((pred != base) & mask), corrected=total(mask & x & ~y),
                broken=total(mask & y & ~x), both_right=total(mask & x & y), both_wrong=total(mask & ~x & ~y),
                new_ok=total(x & mask), old_ok=total(y & mask), change=total(x & mask)-total(y & mask),
                delta=ratio(total(x & mask)-total(y & mask), n))


def paired(panel):
    groups = {"all": np.ones(len(panel), dtype=bool), "Agree": panel.Agree.to_numpy() != 0}
    for group, mask in groups.items():
        now = panel.Flow.to_numpy()[mask]
        for label, column in (("first", "side"), ("end", "actual")):
            target = panel[column].to_numpy()[mask]
            for name in COMPARATORS:
                item = pair(now, panel[name].to_numpy()[mask], target, endpoint=(label == "end"))
                yield dict(subset=group, measure=label, control=name, **item)


def both(fast, slow, name):
    ensure(np.array_equal(fast.d, slow.d) and np.array_equal(fast[name], slow[name]), "simultaneous sign")
    pick = fast[name].to_numpy()
    valid = pick != 0
    up, down = fast.side.to_numpy(), slow.side.to_numpy()
    ha, hb = (pick == up) & valid, (pick == down) & valid
    common = valid & (up != 0) & (down != 0)
    strict = ha & hb & fast.ready.to_numpy().astype(bool) & slow.ready.to_numpy().astype(bool)
    final = (pick == fast.actual.to_numpy()) & (pick == slow.actual.to_numpy()) & valid
    return dict(sent=total(valid), common=total(common), opposite=total(common & (up != down)),
                neither_touched=total(valid & (up == 0) & (down == 0)), fast_only=total(ha & ~hb),
                slow_only=total(~ha & hb), both_correct=total(ha & hb), common_rate=ratio(total(ha & hb), total(common)),
                both_per_sent=ratio(total(ha & hb), total(valid)), both_ready_right=total(strict),
                both_end_right=total(final), both_strict=total(strict & final))


def episodes():
    e = pd.read_csv(ROOT/"premium/market/waves.csv.gz")
    return {key: e.loc[e.window.eq(key) & e.touch.ge(lo) & e.touch.lt(hi)].copy()
            for key, (lo, hi) in SPLITS.items()}


def waves(panel, events, name, side):
    which = events if side == 0 else events[events.side == side]
    pairs = panel[panel.valid.eq(1) & panel[name].ne(0)]
    pairs = pairs if side == 0 else pairs[pairs.side_start == side]
    ensure(pairs.wave_start.is_unique and set(pairs.wave_start) <= set(which.touch), "alien wave")
    right = total(pairs[name] == pairs.side_start)
    wrong = total(pairs[name] == -pairs.side_start)
    ensure(right+wrong == len(pairs), "invalid match")
    lo, hi = SPLITS[panel.window.iat[0]]
    lag = panel.minutes.iat[0]
    # At the beginning d cannot predate the split. Near the end d+41 must fit.
    near_start = which.touch < lo+(31+lag)*M
    near_end = which.touch >= hi-(36-lag)*M
    return dict(waves=len(which), right=right, opposite=wrong, silent=len(which)-len(pairs),
                missed=len(which)-right, recall=ratio(right, len(which)),
                seen_by_anchor=total(pairs["by"]), correct_by_anchor=total((pairs[name] == pairs.side_start) &
                                                                           pairs["by"].eq(1)),
                start_edge=total(near_start), end_edge=total(near_end))


def counts(panel):
    cols = ("Flow", *COMPARATORS)
    hit = panel.side.to_numpy()[:, None] == panel[list(cols)].to_numpy()
    hit &= panel.side.to_numpy()[:, None] != 0
    keys = np.array(sorted(set(panel.month)))
    blocks = (panel.month.to_numpy()[None, :] == keys[:, None]).astype(np.int64)
    return cols, keys, blocks @ hit.astype(np.int64), blocks @ panel.side.ne(0).to_numpy(dtype=int)


def inference(panel):
    cols, keys, hits, n = counts(panel)
    ensure(len(keys) == 12 and n.sum() > 0, "all months represented")
    draw = np.random.Generator(np.random.PCG64(SEED)).integers(0, len(keys), size=(REPS, len(keys)))
    boot_n = n[draw].sum(axis=1)
    ensure(boot_n.min() > 0, "empty resample")
    sampled = hits[draw].sum(axis=1)
    seen = hits.sum(axis=0)
    best = max(seen[1:])
    winner = "|".join(name for name, k in zip(cols[1:], seen[1:]) if k == best)
    rows, leave = [], []
    for opponent in ("Control", "Base", "best"):
        if opponent == "best":
            ref, b = best, sampled[:, 1:].max(axis=1)
        else:
            ref, b = seen[cols.index(opponent)], sampled[:, cols.index(opponent)]
        changes = (sampled[:, 0]-b)/boot_n
        low, high = np.quantile(changes, [.0125, .9875], method="linear")
        rows.append(dict(target=opponent, winner=winner if opponent == "best" else opponent, n=int(n.sum()),
                         new_ok=int(seen[0]), old_ok=int(ref), delta=float((seen[0]-ref)/n.sum()),
                         low=float(low), high=float(high)))
        for i, key in enumerate(keys):
            left = seen-hits[i]
            k = left[1:].max() if opponent == "best" else left[cols.index(opponent)]
            leave.append(dict(target=opponent, removed=key, n=int(n.sum()-n[i]), new_ok=int(left[0]),
                              old_ok=int(k), delta=ratio(left[0]-k, n.sum()-n[i])))
    return rows, leave
