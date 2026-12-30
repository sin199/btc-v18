"""Hold the algorithm fixed. Replace only standardized quarterly quantities with archived trades."""
from pathlib import Path
import json
import sys
import numpy as np
import pandas as pd

from margin_clock.common import M, START, PRIMARY, RECENT, END, CUTS, check, perp, save, write_json
from .flow import GAP, ORDER, HERE, agree, pressure, read_grid, signature, verify
from .source import ROLLS, BAD, bounds, parse, read_pins, schedule
from .quarter_ticks import read_cache
from .predict import CALENDARS, predict, select, train_frame


def build(cache, ticks, original):
    source = read_pins(HERE/"inputs/quarters.csv")
    stamps = pd.read_csv(HERE/"raw/archive.csv").set_index("key")
    prior = pd.read_csv(HERE/"lock/calls.csv")
    prior = prior[prior.clock == "Q"][["window", "month", "h", "d"]]
    ans = original.copy()
    review = []
    for roll in ROLLS:
        a = (roll.value//10**6-START)//M
        b = ((roll+pd.DateOffset(months=3)).value//10**6-START)//M
        block = ans[ans.h.between(a, b-1)]
        calls = prior[prior.h.between(START+a*M, START+b*M-1)].copy()
        for venue, field in [("um", "u"), ("cm", "c")]:
            jobs = [j for j in schedule() if j.roll == roll and j.market == venue]
            zero = bounds(jobs[0])[0]
            original_flows, flows, times = [], [], []
            for job in jobs:
                active = source[job.url]["status"] == "OK"
                kline, digest = parse(job, cache/job.name if active else None)
                check(digest["flow_sha256"] == source[job.url]["flow_sha256"], "original archive")
                original_flows.append(kline)
                if active:
                    panel, note = read_cache(ticks, job)
                    ref = stamps.loc[note["key"]]
                    check(ref.sha256 == note["sha256"] and note["minute_sha256"] == ref.minute_sha256,
                          ("trade data version", job.name))
                    values = 2*panel[:, 1]-panel[:, 0]
                    flows.append(np.where(kline == BAD, BAD, values))
                    times.append(panel[:, 3])
                else:
                    flows.append(kline)
                    times.append(np.zeros_like(kline))
            x = np.concatenate(flows)
            old = np.concatenate(original_flows)
            last = np.concatenate(times)
            j = ((START-zero)//M)+block.h.to_numpy()
            ans.loc[block.index, field] = pressure(x, j)
            if calls.empty:
                continue
            offsets = (calls.h.to_numpy()-zero)//M
            nums = []
            for k in offsets:
                check((old[k-10095:k] != BAD).all(), "unverified bins")
                change = x[k-10095:k] != old[k-10095:k]
                top = int(last[k-15:k].max())
                check(zero+(k-15)*M <= top < zero+k*M, "no active trade")
                nums.append([top, int(change.sum()), int(change[-15:].sum()),
                             int(old[k-15:k].sum()), int(x[k-15:k].sum())])
            calls[field+"_contract"] = jobs[0].symbol
            for name, values in zip(("last", "diff7d15", "diff15", "bar_net", "tape_net"),
                                    np.array(nums).T, strict=True):
                calls[field+"_"+name] = values
            calls[field+"_age_ms"] = calls.h-calls[field+"_last"]
            subset = (calls.h-START)//(5*M)
            calls[field+"_old"] = original.loc[subset, field].to_numpy()
            calls[field+"_new"] = ans.loc[subset, field].to_numpy()
        if len(calls):
            review.append(calls)
    ans["q"] = agree(ans.u.to_numpy(), ans.c.to_numpy())
    ans["ok"] = ((ans.bar == 1) & (ans.quiet == 1) & (ans.q != GAP) & (ans.p != GAP)).astype(int)
    alerts = pd.concat(review, ignore_index=True)
    alerts["age_ms"] = alerts[["u_age_ms", "c_age_ms"]].max(axis=1)
    alerts["any_changed"] = ((alerts.u_old != alerts.u_new) | (alerts.c_old != alerts.c_new))*1
    check(np.array_equal(alerts.d, prior.d), "all quarterly reports")
    return ans, alerts


def screen(grid, p):
    keep = []
    for arm in CALENDARS:
        selected, _, _ = select(grid, arm)
        keep.append(selected)
    a = pd.concat(keep).sort_values(["h", "clock"], ignore_index=True)
    a["d"] = START+(a.h+1)*M
    a["window"] = np.where(a.d < RECENT, "primary", "recent")
    a["month"] = pd.to_datetime(a.d, unit="ms", utc=True).dt.strftime("%Y-%m")
    models, output = [], []
    for t, e in zip(CUTS[:-1], CUTS[1:], strict=True):
        m, part = predict(p, grid, a, t, e)
        models.append(m)
        output.append(part)
    calls = pd.concat(output, ignore_index=True)
    calls["h"] = calls.h*M+START
    return calls, models


def assess(a, b, calls, bars, fits):
    old = pd.read_csv(HERE/"lock/calls.csv")
    days = []
    for name, start, stop in [("past", START, PRIMARY), ("primary", PRIMARY, RECENT), ("recent", RECENT, END)]:
        active = (START+(a.h+1)*M).between(start, stop-1)
        old_a, new_b = a[active], b[active]
        both = old_a.ok.eq(1) & new_b.ok.eq(1)
        days.append(dict(window=name, available=len(old_a), eligible_old=int(old_a.ok.sum()),
                         eligible_new=int(new_b.ok.sum()), eligibility_changed=int((old_a.ok != new_b.ok).sum()),
                         um=int((old_a.u != new_b.u).sum()), cm=int((old_a.c != new_b.c).sum()),
                         common=int((old_a.q != new_b.q).sum()),
                         eligible_changes=int((both & ((old_a.u != new_b.u) | (old_a.c != new_b.c))).sum())))
    compare = []
    for (w, arm), orig in old.groupby(["window", "clock"]):
        current = calls[(calls.window == w) & (calls.clock == arm)]
        z = orig.merge(current, on="d", how="inner", suffixes=("_old", "_new"), validate="1:1")
        compare.append(dict(window=w, clock=arm, n=len(orig), now=len(current), shared=len(z),
                            lost=len(orig)-len(z), added=len(current)-len(z),
                            changed=int((z.First_old != z.First_new).sum()),
                            base_changed=int((z.Base_old != z.Base_new).sum()),
                            close_changed=int((z.Close_old != z.Close_new).sum())))
    train = []
    orig = json.loads((HERE/"lock/models.json").read_text())["blocks"]
    for o, m in zip(orig, fits, strict=True):
        x = train_frame(bars, a, o["start"])
        y = train_frame(bars, b, m["start"])
        both = x.index.intersection(y.index)
        altered = (x.loc[both, ["u", "c"]] != y.loc[both, ["u", "c"]]).any(axis=1)
        train.append(dict(start=m["start"], n=o["n"], raw=m["n"], common_rows=len(both),
                          changed=int(altered.sum()), identical_keys=int(o["training_sha256"] == m["training_sha256"])))
    return list(map(pd.DataFrame, (days, compare, train)))


def run(cache, ticks, bars, flow, dest, temp):
    verify("ORIGIN", "INPUT", "GRID", "FLOW", "ENGINE", "LOCK", "TICKS", "RECOVERY", "RAW", "VARIANT")
    first, p = read_grid(flow), perp(bars)
    other, alerts = build(cache, ticks, first)
    calls, fits = screen(other, p)
    months, changes, training = assess(first, other, calls, p, fits)
    dest.mkdir()
    save(alerts, dest/"age.csv")
    save(months, dest/"slots.csv")
    save(changes, dest/"movement.csv")
    save(training, dest/"training.csv")
    save(calls, dest/"calls.csv")
    write_json(dest/"models.json", dict(grid=signature(other), blocks=fits))
    with temp.open("xb") as f:
        np.save(f, other[ORDER].to_numpy(dtype="<i8"), allow_pickle=False)
    print(months.to_string(index=False))
    print(changes.to_string(index=False))
    print(training.to_string(index=False))


if __name__ == "__main__":
    run(*map(Path, sys.argv[1:]))
