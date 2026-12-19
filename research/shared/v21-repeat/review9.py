"""Post-score time shift attribution. Never trade the later list at the earlier price."""
from argparse import ArgumentParser
from pathlib import Path

import numpy as np
import pandas as pd

from replay9 import SLOT, STEP, check_inputs, read, save, venue_data
from audit6 import _amounts
from exit9 import evaluate

OFFSET = SLOT//2
FOCUS = "period=='main' and window=='open' and side==-1"


def delayed(bars,slots,dates):
    """Shift the original exposures four hours. The new clock crosses the same funding point."""
    times = bars.t.to_numpy()
    raw = bars[list("ohlcv")].to_numpy()
    data = []
    for t in sorted(dates):
        start = t+OFFSET
        i = times.searchsorted(start)
        assert times[i]==start and times[i+95]+STEP==start+SLOT
        due = t+SLOT
        slot = slots[due]
        # The base order uses no ATR signal.
        order = evaluate(raw[i:i+96],-1,0.,48,slot)["base"]
        assert order["status"]=="fill"
        x = bars.o.iat[times.searchsorted(start+STEP)]
        y = bars.c.iat[times.searchsorted(start+SLOT-STEP)]
        independent = _amounts(x,y,-1,slot[0]*slot[1])
        for key in ("funded","funding","gross","net","stress_funded"):
            np.testing.assert_allclose(order[key],independent[key],rtol=0,atol=1e-8)
        data.append(dict(t=t,executed_at=start+STEP,entry=x,exit=y,
                         funding=order["funding"],funded=order["funded"]))
    return pd.DataFrame(data).set_index("t")


def effects(y,links):
    """Use all edges with the original, fixed weights. Missing quotes fail loudly."""
    selected = y.loc[links.t.unique()]
    other = (links.control_t.map(y)*links.weight).groupby(links.t).sum(min_count=1)
    assert y.loc[links.control_t].notna().all() and selected.notna().all()
    return dict(n=len(selected),target=selected.mean(),control=other.mean(),
                gap=(selected-other).mean())


def utc(x):
    return pd.to_datetime(x,unit="ms",utc=True).dt.strftime("%Y-%m-%d %H:%M")


def review(g,detail):
    z = g[g.chosen].copy()
    b = z[z.rule=="base"].set_index("t",drop=False).sort_index()
    assert b.status.eq("fill").all()
    group = np.select([b.prior==0,b.prior==1],["首笔","第二笔"],"第三笔及以后")
    d = detail.set_index("t").reindex(b.index)
    frame = pd.DataFrame({
        "决策UTC":utc(b.t), "时钟":b["shift"].map({0:"原时钟",4:"后移四小时"}),
        "交易所":b.venue.map({"bn":"币安","by":"Bybit"}), "段起点UTC":utc(b.episode),
        "段龄_八小时":b.age, "第几次入选":b.prior+1, "次序":group,
        "状态":b.phase.map({"break":"跌破","follow":"延续","pullback":"回撤或分歧"}),
        "入场UTC":utc(b.t+STEP), "入场价":b.entry, "到期UTC":utc(b.t+SLOT),
        "到期价":b.exit, "基准净基点":b.funded, "含在其中的资金费基点":b.funding,
        "压力净基点":b.stress_funded, "对照数":d.controls.fillna(0).astype(int),
        "对照平均净基点":d.control, "配对差基点":d.delta
    })
    for rule,name in [("delay","延迟"),("fail","止损"),("protect","回撤保护"),("both","合并退出")]:
        r = z[z.rule==rule].set_index("t",drop=False).loc[b.index]
        assert r.status.eq("fill").all()
        if rule=="both":
            frame["合并退出原因"] = r.reason.map({"expiry":"到期","fail":"止损","protect":"回撤保护"})
            frame["合并退出UTC"] = utc(r.t+np.where(r.reason.eq("expiry"),SLOT,49*STEP))
            frame["合并退出价"] = r.exit
        frame[name+"净基点"] = r.funded
    return frame.reset_index(drop=True).round(4)


def run(folder):
    check_inputs()
    book = read(folder/"ledger.csv.gz").query(FOCUS)
    pairs = read(folder/"pairs.csv").query(FOCUS)
    paired = read(folder/"comparisons.csv").query(FOCUS)
    summary = read(folder/"summary.csv").query(FOCUS).set_index(["venue","shift"])
    early = pairs[pairs["shift"]==0]
    late = pairs[pairs["shift"]==4]
    dates = set(early.t)|set(early.control_t)
    out, ledger, records = [],[],[]
    for venue,(bars,slots) in venue_data("main").items():
        base = book[(book.venue==venue)&(book.rule=="base")]
        b = delayed(bars,slots,dates)
        ledger.append(b.reset_index().assign(venue=venue))
        def clock(k):
            return base[base["shift"]==k].set_index("t")
        original, shifted = clock(0), clock(4)
        selected = lambda x: set(x.index[x.chosen & (x.prior>0)])
        overlap = len(selected(original) & {t-OFFSET for t in selected(shifted)})
        a = effects(original.funded,early)
        mid = effects(b.funded,early)
        c = effects(shifted.funded,late)
        for key,result in [(0,a),(4,c)]:
            item = summary.loc[(venue,key)]
            for col in ["target","control","gap"]:
                np.testing.assert_allclose(result[col],item[col],rtol=0,atol=1e-8)
            records.append(review(book[(book.venue==venue)&(book["shift"]==key)],
                                  paired[(paired.venue==venue)&(paired["shift"]==key)]))
        for name,row in zip(("A","B","C"),(a,mid,c),strict=True):
            out.append(dict(venue=venue,case=name,overlap=overlap,**row))
    save(pd.concat(ledger),folder/"shifted_orders.csv")
    save(pd.DataFrame(out),folder/"clock_effect.csv")
    review_table = pd.concat(records).sort_values(["决策UTC","交易所"])
    assert not review_table.duplicated(["决策UTC","交易所"]).any()
    review_table.to_csv(folder/"review.csv",index=False,encoding="utf-8-sig",mode="x")


if __name__=="__main__":
    cli = ArgumentParser(description=__doc__)
    cli.add_argument("folder",type=Path)
    run(cli.parse_args().folder)
