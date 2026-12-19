"""Compare repeated BTC opportunities without counting reused controls as new trials."""
from argparse import ArgumentParser
from pathlib import Path

import numpy as np
import pandas as pd

from replay9 import KEY, RULES, read, save

GROUP = KEY+["venue"]
MAIN = ("main",0,"open",-1,"bn")
METRICS = ("net","gap","second")


def divide(x,n):
    return np.divide(x,n,out=np.full_like(x,np.nan,dtype=float),where=n>0)


def samples(g,links,counts):
    """Each column of counts is one original episode, sorted by start."""
    ids = np.unique(g.episode,return_inverse=True)[1]
    cash = g.funded.to_numpy()
    yes = g.chosen.to_numpy()
    second = yes & g.prior.eq(1).to_numpy()
    w = counts[:,ids]
    def avg(take):
        return divide((w[:,take]*cash[take]).sum(1),w[:,take].sum(1))
    # Rows of A = the picked signals. Columns = all ordinary controls.
    a, b = g.index[yes],g.index[~yes]
    mask = np.zeros((len(a),len(b)))
    targets,controls = a.get_indexer(links.t), b.get_indexer(links.control_t)
    assert (targets>=0).all() and (controls>=0).all()
    mask[targets,controls] = 1.
    assert mask.sum()==len(links)
    available = w[:,~yes] @ mask.T
    counter = divide((w[:,~yes]*cash[~yes]) @ mask.T,available)
    delta = cash[yes]-counter
    weight = w[:,yes]*(available>0)
    gap = divide((weight*np.nan_to_num(delta)).sum(1),weight.sum(1))
    return np.column_stack([avg(yes),gap,avg(second)])


def intervals(frame,links):
    g = frame[frame.prior>0].sort_values("t").set_index("t",verify_integrity=True)
    assert g.status.eq("fill").all() and g.chosen.sum()==58 and len(g)==154
    m = g.episode.nunique()
    draw = np.random.default_rng(2109).integers(m,size=(10000,m))
    counts = np.zeros((10001,m))
    counts[0] = 1
    np.add.at(counts,(np.arange(1,len(counts))[:,None],draw),1)
    result = np.vstack([samples(g,links,part) for part in np.array_split(counts,25)])
    rows = []
    for name, col in zip(METRICS,result.T,strict=True):
        valid = col[1:][np.isfinite(col[1:])]
        lo,hi = np.quantile(valid,[1/120,119/120])
        rows.append(dict(metric=name,point=col[0],lo=lo,hi=hi,valid=len(valid),episodes=m))
    return pd.DataFrame(rows)


def matched(frame,links):
    # If a quote is missing, report how many complete comparisons survive.
    b = frame[frame.status=="fill"].set_index("t",verify_integrity=True)
    use = links[links.t.isin(b.index)&links.control_t.isin(b.index)].copy()
    use["w"] = 1/use.groupby("t").control_t.transform("size")
    exposure = use.groupby("control_t").w.sum()
    n = use.t.nunique()
    answers = dict(edges=len(use),matched=n,controls=len(exposure),
                   max_reuse=int(use.control_t.value_counts().max()) if n else 0,
                   effective_controls=n**2/(exposure@exposure) if n else 0)
    detail = pd.DataFrame(index=use.groupby("t").size().index)
    detail["controls"] = use.groupby("t").size()
    for col,key in [("funded","gap"),("gross","gross_gap"),("funding","funding_gap"),
                    ("stress_funded","stress_gap")]:
        y = b[col].reindex(detail.index)
        other = (use.control_t.map(b[col])*use.w).groupby(use.t).sum()
        answers[key] = (y-other).mean()
        if col=="funded":
            detail["target"] = y
            detail["control"] = other
            detail["delta"] = y-other
            answers.update(target=y.mean(),control=other.mean())
    return answers,detail.reset_index()


def basic(g):
    filled = g[g.status=="fill"]
    y = filled.funded
    by_episode = filled.groupby("episode").funded
    total = by_episode.sum()
    net = total.sort_values(ascending=False,kind="stable")
    ex_two = filled.loc[~filled.episode.isin(net.head(2).index),"funded"].mean()
    return dict(opportunities=len(g),n=len(y),missing=len(g)-len(y),segments=len(net),
                profitable_segments=(net>0).sum(),net=y.mean(),gross=filled.gross.mean(),
                funding=filled.funding.mean(),stress=filled.stress_funded.mean(),
                win=(y>0).mean(),large_loss=(y<=-100).sum(),total=y.sum(),
                ex_top3=y.nsmallest(len(y)-3).mean() if len(y)>3 else np.nan,
                ex_two=ex_two,equal_episodes=by_episode.mean().mean(),
                worst5=y.nsmallest((len(y)+19)//20).mean())


def variants(block):
    sel = block[block.chosen & (block.prior>=1)]
    base = sel[sel.rule=="base"].set_index("t").sort_index()
    for name in RULES:
        b = sel[sel.rule==name].set_index("t").sort_index()
        assert b.index.equals(base.index)
        valid = (b.status=="fill") & (base.status=="fill")
        delta = (b.funded-base.funded)[valid]
        prev = base.funded[valid]
        count = len(prev)
        yield dict(rule=name,**basic(b),pairs=count,delta=delta.mean(),
                   helped=(delta>1e-8).sum(),hurt=(delta< -1e-8).sum(),
                   benefit_losses=delta[prev<0].sum()/count if count else np.nan,
                   effect_winners=delta[prev>=0].sum()/count if count else np.nan,
                   fail=(valid & b.reason.eq("fail")).sum(),
                   protect=(valid & b.reason.eq("protect")).sum())


def split_groups(selected):
    for stage,choice in [("first",selected.prior==0),("repeat",selected.prior>=1),
                         ("second",selected.prior==1),("third_plus",selected.prior>=2)]:
        g = selected[choice]
        yield dict(stage=stage,axis="all",label="all",**basic(g))
        for axis,values in [("year",pd.to_datetime(g.t,unit="ms",utc=True).dt.year),("phase",g.phase)]:
            for level,f in g.groupby(values):
                yield dict(stage=stage,axis=axis,label=str(level),**basic(f))


def gates(summary,ci):
    for r in ci.itertuples():
        yield "bn",0,r.metric+"_valid",r.valid,r.valid>=9900
        yield "bn",0,r.metric+"_lower",r.lo,r.lo>0
    for row in summary.query("period=='main' and window=='open' and side==-1").itertuples():
        v, k = row.venue,row.shift
        for name in ["net","stress","delay","ex_two","gap","second"]:
            x = getattr(row,name)
            yield v,k,name,x,x>0
        yield v,k,"segments",row.segments,row.segments>=15
        yield v,k,"coverage",row.coverage,row.coverage>=.70
        yield v,k,"missing",row.pool_missing,row.pool_missing==0


def run(folder):
    book = read(folder/"ledger.csv.gz")
    all_links = read(folder/"pairs.csv")
    match_index = dict(list(all_links.groupby(KEY)))
    summaries, detail, scenarios, groups = [],[],[],[]
    for key,block in book.groupby(GROUP):
        tags = dict(zip(GROUP,key,strict=True))
        links = match_index.get(key[:-1],all_links.iloc[:0])
        base = block[block.rule=="base"].sort_values("t")
        selected = base[base.chosen]
        repeat = selected[selected.prior>=1]
        calc,paired = matched(base,links)
        if len(paired):
            detail.append(paired.assign(**tags))
        tests = list(variants(block))
        scenarios.extend(tags|v for v in tests)
        groups.extend(tags|v for v in split_groups(selected))
        basic_result = basic(repeat)
        first = selected[selected.prior==0]
        delay = next(v for v in tests if v["rule"]=="delay")
        pool_missing = ((base.prior>=1)&base.status.ne("fill")).sum()+delay["missing"]
        row = dict(**tags,**basic_result,**calc,coverage=calc["matched"]/len(repeat) if len(repeat) else 0,
                   first=first.funded.mean(),second=repeat.loc[repeat.prior==1,"funded"].mean(),
                   third_plus=repeat.loc[repeat.prior>=2,"funded"].mean(),
                   delay=delay["net"],pool_missing=pool_missing)
        summaries.append(row)
        if key==MAIN:
            ci = intervals(base,links)
            for r in ci.itertuples():
                np.testing.assert_allclose(r.point,row[r.metric],rtol=0,atol=1e-8)
    summary = pd.DataFrame(summaries)
    checks = pd.DataFrame(gates(summary,ci),columns=["venue","shift","metric","value","passed"])
    assert len(summary)==32 and len(checks)==42
    for name,out in [("summary",summary),("comparisons",pd.concat(detail)),("variants",pd.DataFrame(scenarios)),
                     ("groups",pd.DataFrame(groups)),("intervals",ci),("decision",checks)]:
        save(out,folder/(name+".csv"))


if __name__=="__main__":
    cli = ArgumentParser(description=__doc__)
    cli.add_argument("folder",type=Path)
    run(cli.parse_args().folder)
