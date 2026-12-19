"""Post-result review. Never use endpoints or future adverse excursions as filters."""
from argparse import ArgumentParser
from pathlib import Path

import numpy as np
import pandas as pd

from collect10 import STEP
from market6 import read, save, venue_data

VENUES = {"bn":"币安","by":"Bybit"}


def utc(t):
    return pd.to_datetime(t,unit="ms",utc=True).strftime("%Y-%m-%d %H:%M")


def first_adverse(path,entry,atr):
    # Path starts at T, filled at row 1 open. Row 47 closes at U.
    assert path.shape==(96,2) and entry>0 and atr>0
    c,v = path.T
    hit = np.flatnonzero((v[1:]>0)&(c[1:]-entry>=atr-1e-8))
    if not len(hit):
        return "never",None
    minutes = int(hit[0]+1)*5
    return ("by_U" if minutes<=235 else "after_U"),minutes


def review(g,bars,venue):
    tape = bars[["c","v"]].to_numpy()
    for r in g.itertuples():
        assert r.side==-1 and np.isfinite(r.late_funded)
        when,minutes = "",None
        group = "保留" if r.s000 and r.s110 else (
            "新增" if r.s110 else "取消" if r.s000 else "仅111")
        cause = ""
        if group in ("新增","取消"):
            cause = "及".join(k for k,change in [("趋势",r.trend0!=r.trend4),
                                                ("费率",r.fund0!=r.fund4)] if change)
            assert cause
        if r.s000:
            i = (r.t-int(bars.t.iat[0]))//STEP
            assert bars.t.iat[i]==r.t and bars.o.iat[i+1]==r.early_entry
            when,minutes = first_adverse(tape[i:i+96],r.early_entry,getattr(r,venue+"_atr"))
        yield {"交易所":VENUES[venue],"原判断UTC":utc(r.t),"迟判断UTC":utc(r.t+48*STEP),
               "原历史资格起始UTC":utc(r.source_episode) if r.memory0 else "",
               "原判空头":int(r.trend0),"迟判空头":int(r.trend4),"原费率通过":int(r.fund0),
               "迟费率通过":int(r.fund4),"原历史通过":int(r.memory0),"迟历史通过":int(r.memory4),
               "原名单000":int(r.s000),"重筛110":int(r.s110),"全更新111":int(r.s111),
               "名单变化":group,"变化条件":cause,
               "原入场价":r.early_entry if r.s000 else None,"原到期价":r.early_exit if r.s000 else None,
               "原到期净基点":r.early_funded if r.s000 else None,
               "仅迟入净基点":r.wait_funded if r.s000 else None,
               "首次逆向1ATR距原入场分钟":minutes,
               "逆向收盘分组":{"by_U":"检查时或更早","after_U":"检查后","never":"未触及","":""}[when],
               "原单趋势失效提前退出净基点":r.cut_funded if r.s000 and not r.trend4 else None,
               "迟入场价":r.late_entry,"迟到期价":r.late_exit,"晚执行净基点含对照":r.late_funded,
               "110相对原立即执行增量基点":(r.late_funded if r.s110 else 0.)-
                                                   (r.early_funded if r.s000 else 0.)}


def episodes(g,venue):
    x = g.loc[g.s000|g.s110].copy()
    assert (x.source_episode>=0).all()
    x["now"] = x.early_funded.where(x.s000,0.)
    x["wait"] = x.late_funded.where(x.s000,0.)
    x["again"] = x.late_funded.where(x.s110,0.)
    total = x.again.sum()-x.now.sum()
    same_time = x.again.sum()-x.wait.sum()
    for e,p in x.groupby("source_episode"):
        delta = p.again.sum()-p.now.sum()
        reselect = p.again.sum()-p.wait.sum()
        yield dict(venue=venue,start=utc(e),original=p.s000.sum(),candidate=p.s110.sum(),
                   original_bp=p.now.sum(),delayed_bp=p.wait.sum(),candidate_bp=p.again.sum(),
                   delta=delta,selection=reselect,other_delta=total-delta,other_selection=same_time-reselect)


def run(folder):
    full = read(folder/"ledger.csv.gz")
    data = venue_data("main")
    detail,segments,losses,causes = [],[],[],[]
    for v in VENUES:
        x = full[(full.period=="main")&(full.window=="open")&(full.side==-1)&(full.venue==v)]
        g = x[x.s000|x.s110|x.s111]
        segments.extend(episodes(g,v))
        rows = pd.DataFrame(review(g,data[v][0],v))
        detail.append(rows)
        old = rows[rows["原名单000"]==1]
        for k,a in old.groupby("逆向收盘分组"):
            y = a["原到期净基点"]
            heavy = y<=-100
            lost = a["迟判空头"]==0
            losses.append(dict(venue=v,timing=k,n=len(y),avg_bp=y.mean(),wins=(y>0).sum(),
                               loss100=heavy.sum(),trend_lost=lost.sum(),caught=(heavy&lost).sum()))
        for (status,key),a in rows[rows["变化条件"]!=""].groupby(["名单变化","变化条件"]):
            y = a["晚执行净基点含对照"]
            causes.append(dict(venue=v,change=status,factor=key,n=len(y),late=y.sum(),
                               contribution=y.sum()*(1 if status=="新增" else -1)))
    save(pd.concat(detail,ignore_index=True).round(4),folder/"review.csv")
    for name,table in [("episodes",segments),("losses",losses),("causes",causes)]:
        save(pd.DataFrame(table),folder/(name+".csv"))


if __name__=="__main__":
    cli = ArgumentParser(description=__doc__)
    cli.add_argument("folder",type=Path)
    run(cli.parse_args().folder)
