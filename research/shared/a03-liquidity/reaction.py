"""Matched four-hour range breaks, using the same expiry across policies."""
import numpy as np
import pandas as pd

POLICIES = ("immediate", "delayed", "held_only", "reverse_failed")


def compare(b, market, index, level, borders):
    candidates = set(index)
    last = -20
    rows = []
    hi, lo = borders["hi48_"], borders["lo48_"]
    both = level.both48.to_numpy().astype(bool)
    for j in index:
        if j <= last+12 or both[j] or j+1 not in candidates:
            continue
        side = int(b[j, 4] > hi[j])-int(b[j, 4] < lo[j])
        if side == 0:
            continue
        last = j
        bound = hi[j] if side == 1 else lo[j]
        held = side*(b[j+1, 4]-bound) > 0
        for policy in POLICIES:
            i = j + int(policy != "immediate")
            s = side
            if not held and policy == "held_only":
                s = 0
            if not held and policy == "reverse_failed":
                s = -side
            gross = net = 0.
            entry = invalid = np.nan
            end = b[j+12, 4]
            if s:
                entry = b[i+2, 1]
                buy_in, finish = entry*(1+s*0.0002), end*(1-s*0.0002)
                gross = 10000*s*(end/entry-1)
                net = (10000*s*(finish-buy_in)-5*(finish+buy_in))/entry
                # A failed long break includes equality. Its reversal fails only
                # if another close is strictly above that same boundary (vice versa for shorts).
                outside = side*(b[i+1:j+13, 4]-bound) > 0
                wrong = np.flatnonzero(outside != (s == side))
                if len(wrong):
                    invalid = i+1+wrong[0]
            rows.append(dict(market=market, j=j, break_ms=int(b[j, 0])+300000,
                             side=side, boundary=bound, first=b[j, 4], second=b[j+1, 4],
                             held=held, policy=policy, i=i, action=s, invalid=invalid,
                             entry=entry, end=end, gross_bp=gross, net_bp=net))
    tape = pd.DataFrame(rows)
    stats = []
    for name, all_rows in tape.groupby("policy", sort=False):
        for group, data in (("all", all_rows), ("held", all_rows[all_rows.held]),
                            ("failed", all_rows[~all_rows.held])):
            trades = data[data.action != 0]
            stats.append(dict(market=market, policy=name, group=group, cases=len(data),
                trades=len(trades), invalid=trades.invalid.count(),
                invalid_before_entry=(trades.invalid < trades.i+2).sum(),
                positive_gross=(trades.gross_bp > 0).sum(), gross_bp=trades.gross_bp.mean(),
                net_trade_bp=trades.net_bp.mean(), net_case_bp=data.net_bp.mean()))
    return tape, stats
