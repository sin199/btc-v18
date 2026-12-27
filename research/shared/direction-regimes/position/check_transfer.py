"""Audit the expanded roster, fixed decisions and transport comparisons without the scoring code."""
from pathlib import Path
import json
import sys
import numpy as np
import pandas as pd
from near.archive import check,pinned
from near.inputs import MIN
from premium.files import START,dump
from first_move.verify_fit import raw
from .check_fit import decode
from .source import ROOT,verify


def recalculate(k,cov,origin):
    votes = pd.read_csv(ROOT/"expanded/predictions.csv.gz")
    ov = pd.read_csv(ROOT/"locked/votes.csv.gz")
    parent = ROOT.parent
    begin,split,end = [int(pd.Timestamp(v).timestamp())*1000 for v in ["2023-12-01","2026-06-01","2026-12-01"]]
    check(pd.read_csv(ROOT/"expanded/outside_window.csv").empty,"all clocks in window")
    for name,path,col in [("H",pinned("locked/calls.csv.gz"),"G"),("P",parent/"premium/locked/actions.csv.gz","P")]:
        full = pd.read_csv(path,usecols=["t",col])
        take = full[(full.t>=begin)&(full[col]!=0)]
        sub = votes[votes.panel==name]
        check(np.array_equal(take.t,sub.t) and np.array_equal(take[col],sub.orig),"complete side history")
    t = votes.t.to_numpy()
    stops = np.where(t<split,split,end)
    months = pd.to_datetime(t,unit="ms")
    expected = np.array([int(pd.Timestamp(year=dt.year-int(dt.month<6),month=6 if 6<=dt.month<12 else 12,
                                              day=1,tz="UTC").value//10**6) for dt in months])
    check(np.array_equal(expected,votes.block) and np.array_equal(votes.window=="primary",t<split)
          and (t+37*MIN<=stops).all(),"time partitions")
    check(votes.t.is_unique and np.array_equal(votes.t.isin(ov.t),votes.selected),"immutable selection")
    check(np.array_equal(votes.O,np.sign(votes.orig)),"sign")
    j = (t-START)//MIN
    a = t//300000-2
    stop = a*5-START//MIN
    r = a-origin//300000
    check((r>=6).all() and (k[j[:,None]-np.arange(16),4]>0).all(),"minute inputs")
    area = np.vstack([np.zeros(2,dtype=np.int64),np.cumsum(k[:,4:6],axis=0)])
    count = np.r_[0,np.cumsum(k[:,4]==0)]
    holes = np.r_[0,np.cumsum(~np.isfinite(cov[:,0]))]
    ok = ((holes[r+1]-holes[r-6])==0)&((count[stop]-count[stop-30])==0)
    check(np.array_equal(votes.status,np.where(ok,"ok","incomplete")),"fallback")
    def section(endpoint,length):
        v = area[endpoint]-area[endpoint-length]
        return (k[endpoint-1,3]/k[endpoint-length,0]-1)*1e4,2*v[:,1]/np.maximum(1,v[:,0])-1
    rv,fv = section(stop,30)
    oi = np.log(cov[r,0])-np.log(cov[r-6,0])
    delta = 2/(1+cov[r-6,1:])-2/(1+cov[r,1:])
    accounts,size,global_count = delta.T
    design = np.column_stack([*section(j,15),*section(j+1,1),rv,fv,oi,rv*oi,fv*oi,
                              global_count,accounts-global_count,size-accounts])
    z = np.column_stack([abs(votes.orig)/1e8,design*votes.O.values[:,None]])
    z[:,7]=oi
    train = pd.read_csv(ROOT/"locked/training.csv.gz").query("used==1")
    records = json.loads((ROOT/"locked/fits.json").read_text())["fits"]
    use = np.zeros(len(votes),int)
    maxdiff=0
    for w in records:
        def mask(f):
            return (f.block.eq(w["block"])&f.panel.eq(w["panel"])&f.O.eq(w["side"])).to_numpy()
        test,prior=mask(votes),mask(train)
        use+=test
        strength=np.sort(np.abs(train.orig.values[prior]))
        # Explicit linear interpolation, rather than the production quantile function.
        bands=[]
        for q in [.5,.9,.995]:
            point = q*(len(strength)-1)
            i = int(point)
            bands.append(strength[i]+(point-i)*(strength[i+1]-strength[i]))
        counts = (np.abs(votes.orig.values[test,None])>np.array(bands)).sum(1)
        check(np.array_equal(votes.band.values[test],counts),"training strength band")
        design = (np.minimum(np.maximum(z[test],w["lower"]),w["upper"])-w["mean"])/w["scale"]
        x = np.column_stack([np.ones(len(design)),design])
        logits = x@np.asarray(w["X"]).T
        new = np.where(ok[test],np.rint(1.e8*(logits[:,0]-logits[:,1])),0).astype(int)
        err = int(abs(votes.margin.values[test]-new).max())
        maxdiff=max(maxdiff,err)
        check(np.array_equal(votes.X.values[test],np.where(new>=0,w["side"],-w["side"])), "unchanged extrapolation")
    check((use==1).all() and maxdiff<=1,"fit assignment")
    return votes,maxdiff


def scores(k,v):
    result = []
    ids = (v.t.values-START)//MIN
    for lag in [180,360]:
        i = ids+lag//60
        first,last = k[i,0],k[i+30,0]
        good = (k[i,4]>0)&(k[i+30,4]>0)
        delta = (last-first)*good
        a,b = delta*v.O.values>0,delta*v.X.values>0
        flip = v.X.ne(v.O)
        batch = v.assign(lag=lag,n=1,orig_ok=a,new_ok=b,changed=flip,dead=v.status.ne("ok"),
                         saved=b&~a,broke=a&~b,unpriced=~good,flat=good&(first==last),
                         unresolved=flip&(delta==0),delta=b.astype(int)-a.astype(int))
        result.append(batch)
    return pd.concat(result,ignore_index=True)


def tables(data):
    keys = ["panel","window","lag","selected"]
    values = ["n","orig_ok","new_ok","changed","saved","broke","dead","flat","unpriced","unresolved","delta"]
    counts = {}
    path = ROOT/"comparison"
    for title,extra in [("cells",["block","O","band"]),("bands",["O","band"]),("sides",["O"]),("summary",[])]:
        cols = keys+extra
        check_table = pd.read_csv(path/(title+".csv")).set_index(cols).sort_index()
        truth = data.groupby(cols)[values].sum().sort_index()
        check(truth.index.equals(check_table.index) and np.array_equal(truth.values,check_table[values].values),title)
        for ratio,num in [("original_rate","orig_ok"),("new_rate","new_ok"),("change_rate","changed"),("delta_rate","delta")]:
            np.testing.assert_allclose(truth[num]/truth.n,check_table[ratio],rtol=1e-12)
        counts[title]=len(truth)
    prices = pd.read_csv(path/"prices.csv")
    old = pd.read_csv(ROOT/"results/ledger.csv.gz")
    for row in prices.itertuples():
        def take(z):
            return z[(z.lag==row.lag)&(z.panel==row.panel)&(z.window==row.window)].sort_values("t")
        a = take(data[data.selected==1])
        b = take(old[old.model==row.model])
        x = a["orig_ok" if row.model=="O" else "new_ok"].values
        check(np.array_equal(a.t,b.t) and (len(a),sum(x),b.right.sum(),sum(x!=b.right.values))==
              (row.n,row.minute,row.trades,row.mismatch),"matched clocks")
    matched = pd.read_csv(path/"matched.csv")
    for r in matched.itertuples():
        f=data[(data.panel==r.panel)&(data.window==r.window)&(data.lag==r.lag)]
        inputs,others=[],[]
        size=0
        for _,z in f.groupby(["block","O","band"]):
            chosen=z[z.selected==1]
            rest=z[z.selected==0]
            if len(chosen) and len(rest):
                size+=1
                inputs.append(chosen.assign(weight=1.))
                others.append(rest.assign(weight=len(chosen)/len(rest)))
        check(size==r.matched_cells and sum(len(z) for z in inputs)==r.paired,"paired count")
        for name,frames in (("selected",inputs),("other",others)):
            part=pd.concat(frames)
            for metric,val in [("original_rate","orig_ok"),("new_rate","new_ok"),("change_rate","changed"),("delta_rate","delta")]:
                check(abs((part.weight*part[val]).sum()/r.paired-getattr(r,name+"_"+metric))<1e-12,"weighted rate")
    return dict(**counts,prices=len(prices),disagreements=int(prices.mismatch.sum()),matched=len(matched))


def run(cache,market,dest):
    verify("LOCK","EXPANDED","COMPARISON","RESULTS")
    k=raw(market)
    q,start=decode(cache)
    v,err=recalculate(k,q,start)
    out=tables(scores(k,v))
    out.update(n=len(v),selected=int(v.selected.sum()),max_rounding_unit=err)
    dump(out,dest)
    print(out)


if __name__=="__main__":
    run(*map(Path,sys.argv[1:]))
