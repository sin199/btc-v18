"""Separate trend exposure from funding selection, using matched historic strata."""
from argparse import ArgumentParser
from pathlib import Path

import numpy as np
import pandas as pd

from replay8 import HISTORY, END, DAY, read, save, RULES

KEY = ["period", "venue", "window", "side"]
STRATA = ["year", "hour", "band"]
METRICS = ["net", "adjusted", "first"]


def mark(block):
    b = block.sort_values("t").copy()
    dt = pd.to_datetime(b.t, unit="ms", utc=True)
    b["year"], b["hour"] = dt.dt.year, dt.dt.hour
    b["first"] = b.chosen & ~b.duplicated(["chosen", "episode"])
    assert b.t.is_unique
    return b


def averages(g):
    yes, no = g[g.chosen], g[~g.chosen]
    result = dict(picked=len(yes), control=len(no))
    for key in ("funded", "gross", "funding", "stress_funded"):
        result["pick_"+key] = yes[key].mean()
        result["other_"+key] = no[key].mean()
    return result


def cells(b, keys):
    valid = b[b.status=="fill"]
    rows = []
    for k, g in valid.groupby(keys):
        rows.append(dict(zip(keys,k,strict=True)) | averages(g))
    return pd.DataFrame(rows)


def standardized(frame):
    supported = frame[(frame.picked>0) & (frame.control>0)]
    weights = supported.picked
    out = dict(matched=int(weights.sum()), controls=int(supported.control.sum()))
    for src, name in [("funded","adjusted"), ("gross","gross_gap"),
                      ("funding","funding_gap"), ("stress_funded","stress_gap")]:
        x, y = supported["pick_"+src], supported["other_"+src]
        out[name] = np.average(x-y, weights=weights) if len(x) else np.nan
        if src=="funded":
            out["matched_pick"] = np.average(x, weights=weights) if len(x) else np.nan
            out["matched_other"] = np.average(y, weights=weights) if len(x) else np.nan
    return out


def comparison(b, strata, episodes):
    filled = b[b.status=="fill"]
    selected = filled[filled.chosen]
    y = selected.funded
    others = filled[~filled.chosen]
    episodes = episodes[episodes.picked>0]
    largest = (episodes.pick_funded*episodes.picked).idxmax()
    top = episodes.loc[largest]
    same = standardized(episodes)
    stats = standardized(strata)
    return dict(signals=len(b), missing=len(b)-len(filled), n=len(y), controls_all=len(others),
                net=y.mean(), win=(y>0).mean(), other=others.funded.mean(), all_trend=filled.funded.mean(),
                stress=selected.stress_funded.mean(), gross=selected.gross.mean(),
                funding=selected.funding.mean(), ex3=y.nsmallest(len(y)-3).mean() if len(y)>3 else np.nan,
                first=selected.loc[selected["first"],"funded"].mean(), segments=len(episodes),
                segment_mean=episodes.pick_funded.mean(), strongest_episode=int(top.episode),
                strongest_total=top.pick_funded*top.picked, total=y.sum(),
                ex_segment=selected.loc[selected.episode!=top.episode,"funded"].mean(),
                same_n=same["matched"], same_gap=same["adjusted"],
                coverage=stats["matched"]/len(y), **stats)


def ratio(a, b):
    return np.divide(a, b, out=np.full_like(a, np.nan, dtype=float), where=b>0)


def measures(s):
    # The first two columns store a count and cash per first selection.
    cells = s[:,2:].reshape(len(s),-1,4)
    yes, y, no, n = (cells[:,:,j] for j in range(4))
    weight = np.where(no>0, yes, 0.)
    gap = np.nan_to_num(ratio(y,yes)-ratio(n,no), nan=0.)
    return np.column_stack([ratio(y.sum(1),yes.sum(1)),
                            ratio((gap*weight).sum(1),weight.sum(1)), ratio(s[:,1],s[:,0])])


def bootstrap(b):
    assert b.status.eq("fill").all() and len(b)==540 and b.chosen.sum()==90
    n = (END-HISTORY)//DAY
    band = b.groupby(STRATA).ngroup().to_numpy()
    day = ((b.t-HISTORY)//DAY).to_numpy()
    y = b.funded.to_numpy()
    first = b["first"].to_numpy()
    pos = 2+4*band+2*(~b.chosen).to_numpy().astype(int)
    daily = np.zeros((n, 2+4*(band.max()+1)))
    np.add.at(daily, (day,pos), 1.)
    np.add.at(daily, (day,pos+1), y)
    np.add.at(daily, (day[first],0), 1.)
    np.add.at(daily, (day[first],1), y[first])
    point = measures(daily.sum(axis=0, keepdims=True))[0]
    # Circular rolling sums include empty days and retain both slots of any sampled day.
    prefix = np.cumsum(np.vstack((np.zeros(daily.shape[1]), daily, daily[:27])), axis=0)
    starts = np.random.default_rng(2108).integers(n, size=(10000,(n+27)//28))
    widths = np.minimum(28,n-28*np.arange(starts.shape[1]))
    draws = []
    for chunk in np.array_split(starts, 100):
        totals = (prefix[chunk+widths]-prefix[chunk]).sum(axis=1)
        draws.append(measures(totals))
    for name, value, series in zip(METRICS,point,np.vstack(draws).T,strict=True):
        valid = series[np.isfinite(series)]
        lo, hi = np.quantile(valid,[1/120,119/120])
        yield dict(metric=name, point=value, lo=lo, hi=hi, valid=len(valid))


def alternatives(block):
    chosen = block[block.chosen]
    ref = chosen[chosen.rule=="base"].set_index("t").sort_index()
    for rule in RULES:
        g = chosen[chosen.rule==rule].set_index("t").sort_index()
        np.testing.assert_array_equal(g.index,ref.index)
        used = g.status.ne("missing") & ref.status.ne("missing")
        a, b = g[used], ref[used]
        fill = a.status.eq("fill")
        y, old = a.funded, b.funded
        executed = a[fill]
        # Splitting delays from selection prevents an unmatched per-fill comparison.
        diff = y-old
        assert (y[~fill]==0).all()
        curve = np.r_[0.,y.cumsum()]
        yield dict(rule=rule, signals=len(g), missing=(~used).sum(), trades=fill.sum(),
                   tail_fill=y[fill].nsmallest((fill.sum()+19)//20).mean(),
                   drawdown=(np.maximum.accumulate(curve)-curve).max(),
                   skipped=(~fill).sum(), event=y.mean(), per_fill=y[fill].mean(),
                   stress_event=a.stress_funded.mean(), base=old.mean(), delta=diff.mean(),
                   timing=diff[fill].sum()/len(a), skipped_effect=-old[~fill].sum()/len(a),
                   skipped_wins=(old[~fill]>0).sum(), skipped_losses=(old[~fill]<0).sum(),
                   invalid=executed.reason.eq("invalid").sum(),
                   reversal=executed.reason.eq("reversal").sum(),
                   mean_delay_min=executed.entry_i.mean()*5,
                   mean_entry_gain_bp=(10000*a.side[fill]*(1-a.entry[fill]/b.entry[fill])).mean(),
                   helped=(diff>1e-8).sum(), hurt=(diff < -1e-8).sum())


def gates(summary, alt, ci):
    for row in ci.itertuples():
        yield "bn", row.metric+"_valid", row.valid, 9900, row.valid>=9900
        yield "bn", row.metric+"_lower", row.lo, 0., row.lo>0
    for v in ("bn","by"):
        s = summary[(summary.venue==v)&(summary.period=="main")&(summary.side==-1)]
        base = s[s.window=="open"].iloc[0]
        check = s[s.window=="midnight"].iloc[0]
        delay = alt[(alt.venue==v)&(alt.period=="main")&(alt.side==-1)&
                    (alt.window=="open")&(alt.rule=="delay")].iloc[0]
        if v=="by":
            for name in METRICS:
                yield v, name, base[name], 0., base[name]>0
        yield v, "missing", base.missing+delay.missing, 0., base.missing+delay.missing==0
        yield v, "coverage", base.coverage, .8, base.coverage>=.8
        yield v, "segments", base.segments, 30, base.segments>=30
        for name in ("stress","ex3","ex_segment"):
            yield v, name, base[name], 0., base[name]>0
        yield v, "delay", delay.event, 0., delay.event>0
        for name in ("net","adjusted"):
            yield v, "midnight_"+name, check[name], 0., check[name]>0


def run(folder):
    ledger = read(folder/"ledger.csv.gz")
    summaries, variants, strata, episodes = [], [], [], []
    for key, group in ledger.groupby(KEY):
        tag = dict(zip(KEY,key,strict=True))
        b = mark(group[group.rule=="base"])
        c = cells(b, STRATA)
        e = cells(b, ["episode"])
        summaries.append(tag | comparison(b,c,e))
        variants.extend(tag | record for record in alternatives(group))
        strata.append(c.assign(**tag))
        episodes.append(e.assign(**tag))
        if key==("main","bn","open",-1):
            ci = pd.DataFrame(bootstrap(b))
            for row in ci.itertuples():
                np.testing.assert_allclose(row.point,summaries[-1][row.metric],rtol=0,atol=1e-8)
    s, v = pd.DataFrame(summaries), pd.DataFrame(variants)
    checks = pd.DataFrame(gates(s,v,ci), columns=["venue","metric","value","threshold","passed"])
    assert len(s)==16 and len(v)==112
    for name, table in [("summary",s), ("variants",v), ("strata",pd.concat(strata)),
                        ("episodes",pd.concat(episodes)), ("intervals",ci), ("decision",checks)]:
        save(table, folder/(name+".csv"))


if __name__ == "__main__":
    cli = ArgumentParser(description=__doc__)
    cli.add_argument("folder", type=Path)
    run(cli.parse_args().folder)
