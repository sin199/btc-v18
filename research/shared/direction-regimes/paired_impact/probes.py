"""Short horizons with the same independent market reference on every paired K direction."""
from pathlib import Path
import sys
import numpy as np
import pandas as pd
from premium.tape import read,seconds
from onset_clock.tape import items
from .base import OLD,check,previous,save
from .grade import calls,points,summarize

OFFSETS = [90,180,360]
HORIZONS = [10,30,60,120,300,900,1800]
NAMES = ["O","X","A","J","D","G"]


def kcalls():
    f = calls()
    return f[(f.clock=="K")&f.method.isin(NAMES)]


def extract(cache,dest):
    previous("days.csv","tape.csv","market/quotes.csv.gz")
    targets = kcalls().t.unique()
    offsets = sorted({s+h for s in OFFSETS for h in [0]+HORIZONS})
    dt = np.array(offsets)[None,:]
    want = (targets[:,None]//1000+dt).ravel()
    check(max(offsets)+10<=37*60,"truncated path")
    ts,values,records = [],[],[]
    for item in items():
        x,info = read(cache,item)
        records.append(info)
        ts.append(seconds(item[3])+pd.Timestamp(item[0],tz="UTC").value//10**9)
        values.append(x[:,[0,1,13]].copy())
    pd.testing.assert_frame_equal(pd.DataFrame(records),pd.read_csv(OLD/"tape.csv"))
    time = np.concatenate(ts)
    raw = np.concatenate(values)
    check(np.all(np.diff(time)>0),"deduplicated archive")
    loc = time.searchsorted(want)[:,None]+np.arange(10)
    check((time[loc]==want[:,None]+np.arange(10)).all(),"missing reference second")
    selected = raw[loc]
    present = selected[:,:,0]>0
    i = np.where(present.any(1),present.argmax(1),9)
    ms,price = selected[np.arange(len(want)),i,:2].T
    check(np.all((ms==0)==(price==0)),"unpaired price")
    gap = (selected[:,:,2].cumsum(1)[np.arange(len(want)),i]>0).astype(int)
    table = pd.DataFrame(dict(t=np.repeat(targets,len(offsets)),sec=np.tile(offsets,len(targets)),
                              ms=ms,price=price,id_jump=gap))
    measures(table)
    save(table,dest)
    print(len(table),"unique references,",sum(price==0),"absent,",sum(gap),"identifier flags")


def measures(q):
    check(not q.duplicated(["t","sec"]).any(),"duplicate probe point")
    quote = pd.read_csv(OLD/"market/quotes.csv.gz").set_index(["t","lag"])
    groups = []
    for lag in OFFSETS:
        for h in HORIZONS:
            p = q[q.sec==lag].merge(q[q.sec==lag+h],on="t",validate="1:1",
                                   suffixes=("","_out"))
            p = p.assign(lag=lag,horizon=h,entry=p.price,end=p.price_out,
                         entry_ms=p.ms,end_ms=p.ms_out,gap_path=np.maximum(p.id_jump,p.id_jump_out))
            for a,expected in [("entry",lag),("end",lag+h)]:
                gap = p[a+"_ms"]-p.t-1000*expected
                check(((p[a]==0)&p[a+"_ms"].eq(0)|gap.between(0,9999)).all(),"bad probe time")
            if h==1800 and lag!=90:
                cols = ["entry","entry_ms","end","end_ms"]
                local = p.set_index(["t","lag"])[cols]
                check(local.equals(quote.loc[local.index,cols]),"different 30m prices")
            groups.append(p)
    return pd.concat(groups,ignore_index=True)


def run(source,out):
    previous("market/quotes.csv.gz","market/quality.csv.gz","settlements.csv")
    q = measures(pd.read_csv(source))
    flag = pd.read_csv(OLD/"market/quality.csv.gz")[["t","flag"]]
    f = kcalls()
    g = f.merge(flag,on="t",validate="m:1").merge(q,on="t")
    check(len(g)==len(f)*len(OFFSETS)*len(HORIZONS),"probe completeness")
    # The short experiment has no 20 bp eligibility test. Use only return metrics.
    g = g.assign(pre_sec=-1,hit_sec=-1,first_side=0)
    data = points(g,"first").assign(horizon=g.horizon)
    from .grade import PATH
    tab = summarize(data.drop(columns=PATH),["window","clock","method","lag","horizon"])
    save(tab,out)
    print("rows",len(tab),"entry/exit ID flag counted once per pair")


if __name__=="__main__":
    {"extract":extract,"score":run}[sys.argv[1]](*map(Path,sys.argv[2:]))
