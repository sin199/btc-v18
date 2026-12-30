"""Factor-by-factor and receipt-time checks. No post-score optimization."""
from pathlib import Path
import sys
import numpy as np
import pandas as pd

from margin_clock.common import check, save
from .flow import HERE, verify
from .grade import score, summarize
from .receipts import waves

FAMILY = [("First", "Base"), ("First", "Close"), ("First", "WithQ"), ("First", "Prior"),
          ("Close", "CloseBase"), ("Base", "CloseBase"), ("CloseBase", "First")]
ARMS = ["Q", "P", "Old", "FreshQ", "FreshP", "EqualQ", "EqualP", "QBase", "QClose"]
LINKS = [("Q", "Old"), ("Q", "P"), ("EqualQ", "EqualP"), ("FreshQ", "Q"),
         ("FreshP", "P"), ("Q", "QBase"), ("Q", "QClose")]


def compare(a):
    rows = []
    for (win, clock, lag), g in a[a.clock != "Old"].groupby(["window", "clock", "minutes"]):
        for name, control in FAMILY:
            z = g.loc[g.prior_block > 0] if control == "Prior" else g
            for tag, target in (("first", "touch_side"), ("end", "actual")):
                use = z[z[target] != 0] if tag == "first" else z
                for side, sign in (("all", 0), ("long", 1), ("short", -1)):
                    q = use if sign == 0 else use[use[name] == sign]
                    good = (q[name] == q[target]) & q[name].ne(0)
                    old = (q[control] == q[target]) & q[control].ne(0)
                    changed = q[name] != q[control]
                    rows.append(dict(window=win, clock=clock, minutes=lag, metric=tag, rule=name,
                                     control=control, side=side, n=len(q), hit=int(good.sum()),
                                     base_hit=int(old.sum()), changed=int(changed.sum()),
                                     fixed=int((good & ~old).sum()), spoiled=int((old & ~good).sum()),
                                     neither=int((changed & ~good & ~old).sum()),
                                     delta_pp=100*(good.mean()-old.mean()) if len(q) else None))
    return pd.DataFrame(rows)


def followup(a):
    raw = a.loc[a.clock.isin(["Q", "P"])]
    blocks = []
    for name in ("First", "Prior", "Agree", "Close", "Base", "CloseBase"):
        part = raw[raw.prior_block > 0] if name in ("Prior", "Agree") else raw
        if name == "Agree":
            part = part[part.Agree != 0]
        blocks.append(score(part, name))
    by_block = summarize(pd.concat(blocks), ["clock", "window", "block", "minutes", "rule"])
    intervals = []
    for tag, mask in (("all", raw.d.notna()), ("kept", raw.fresh.eq(1)), ("cancel", raw.fresh.eq(0))):
        z = score(raw[mask], "First").assign(receipt=tag)
        intervals += [z.assign(side="all"), z]
    retained = summarize(pd.concat(intervals), ["clock", "window", "minutes", "receipt", "side"])
    transfer = []
    old = raw[raw.prior_block > 0]
    for tag, g in [("stable", old[old.Prior == old.First]), ("changed", old[old.Prior != old.First]),
                   ("same_sample", old)]:
        for name in ("First", "Prior"):
            step = score(g, name).assign(group=tag)
            transfer += [step.assign(side="all"), step]
    keys = ["clock", "window", "minutes", "group", "rule", "side"]
    return by_block, retained, summarize(pd.concat(transfer), keys)


def transitions(base):
    rows = []
    for (clock, window), g in base.groupby(["clock", "window"]):
        name = "X" if clock == "Old" else "First"
        for fast, slow in ((2, 5), (2, 7), (5, 10)):
            v, w = [g[g.minutes == lag].sort_values("d").reset_index(drop=True) for lag in (fast, slow)]
            check(v.d.equals(w.d) and v[name].equals(w[name]), "paired lags")
            for side, sign in (("all", 0), ("long", 1), ("short", -1)):
                k = v[name] != 0 if not sign else v[name] == sign
                for tag in ("end", "first", "strict"):
                    def hit(x):
                        if tag == "end":
                            return x.actual == x[name]
                        if tag == "first":
                            return x.touch_side == x[name]
                        return (x.touch_side == x[name]) & x.sustained.eq(1)
                    i, j = hit(v)[k], hit(w)[k]
                    rows.append(dict(clock=clock, window=window, side=side, metric=tag, fast=fast, slow=slow,
                        n=int(k.sum()), both=int((i & j).sum()), fast_only=int((i & ~j).sum()),
                        slow_only=int((j & ~i).sum()), neither=int((~i & ~j).sum()),
                        both_resolved=int((k & v.touch_side.ne(0) & w.touch_side.ne(0)).sum()),
                        first_flip=int((k & (v.touch_side*w.touch_side < 0)).sum()),
                        end_flip=int((k & (v.actual*w.actual < 0)).sum())))
    return pd.DataFrame(rows)


def schedules(part):
    p = {k: v.sort_values("d").copy() for k, v in part.groupby("clock")}
    limits = part[part.clock.ne("Old")].groupby(["month", "clock"]).size().unstack(fill_value=0).min(axis=1)
    groups = {}
    for arm in ("Q", "P"):
        g = p[arm]
        groups[arm] = (g, "First")
        groups["Fresh"+arm] = (g[g.fresh == 1], "First")
        equal = g[g.groupby("month").cumcount() < g.month.map(limits)]
        groups["Equal"+arm] = (equal, "First")
    for arm in ("Base", "Close"):
        groups["Q"+arm] = (p["Q"], arm)
    groups["Old"] = (p["Old"], "X")
    check(len(groups["EqualQ"][0]) == len(groups["EqualP"][0]), "equal quota")
    return groups


def panels(a, stamps, tag):
    out = stamps.copy()
    counts = []
    for key, (g, rule) in schedules(a).items():
        g = g[g[rule] != 0]
        attached = g[g["wave_"+tag] > 0].set_index("wave_"+tag)
        check(attached.index.is_unique, "two calls linked to one wave")
        check(attached.index.isin(stamps.touch).all(), "wave index")
        r = attached.reindex(stamps.touch)
        out[key+"_d"] = r.d.fillna(0).astype("int64").to_numpy()
        out[key+"_side"] = r[rule].fillna(0).astype("int64").to_numpy()
        for lab, s in (("all", 0), ("up", 1), ("down", -1)):
            v = out[out.side == s] if s else out
            b = g[g[rule] == s] if s else g
            right = v[key+"_side"] == v.side
            early = v[key+"_d"]+int(a.minutes.iat[0])*60000 <= v.anchor
            counts.append(dict(arm=key, side=lab, alerts=len(b), events=len(v), covered=int(right.sum()),
                               missed=int((~right).sum()), wrong=int((v[key+"_side"] == -v.side).sum()),
                               silent=int((v[key+"_side"] == 0).sum()),
                               by_anchor=int((right & early).sum()), after_anchor=int((right & ~early).sum()),
                               per100=100*right.sum()/len(b) if len(b) else None))
    pairs = []
    for x, y in LINKS:
        current, prior = [out[k+"_side"] == out.side for k in (x, y)]
        pairs.append(dict(arm=x, control=y, both=int((current & prior).sum()),
                          added=int((current & ~prior).sum()), lost=int((prior & ~current).sum()),
                          missed_both=int((~current & ~prior).sum())))
    return pd.DataFrame(counts), pd.DataFrame(pairs), out


def coverage(a):
    reference = waves()
    stack = [[], [], []]
    for (win, lag), sub in a.groupby(["window", "minutes"]):
        for tag in ("start", "last"):
            for part, dataset in zip(stack, panels(sub, reference[win], tag), strict=True):
                if "touch" in dataset and lag not in (2, 5):
                    continue
                part.append(dataset.assign(window=win, minutes=lag, boundary=tag))
    return [pd.concat(z, ignore_index=True) for z in stack]


def run(dest):
    verify("ORIGIN", "LOCK", "RESULT", "CHECKS")
    a = pd.read_csv(HERE/"results/joined.csv.gz", float_precision="round_trip")
    blocks, freshness, transfer = followup(a)
    count, paired, linkage = coverage(a)
    dest.mkdir()
    save(blocks, dest/"blocks.csv")
    save(freshness, dest/"fresh.csv")
    save(transfer, dest/"transfer.csv")
    save(compare(a), dest/"changes.csv")
    save(transitions(a), dest/"latency.csv")
    save(count, dest/"waves.csv")
    save(paired, dest/"movement.csv")
    save(linkage, dest/"events.csv.gz")


if __name__ == "__main__":
    run(Path(sys.argv[1]))
