"""Run fixed A02 on archived inputs only. No live connections."""
import argparse
import gzip
from pathlib import Path
from signals import BASE, METHODS, FOLDS, D, BAR, ROOT, estimate, snapshot
from score import events, ledger, pairing
import numpy as np
import pandas as pd


def opportunities(b, ev, index):
    possible, earlier = [], []
    allowed = set(index)
    for row in ev.itertuples():
        count, usable = 0, 0
        for i in range(row.e-12,min(row.e-1,row.first-1)):
            # At least 2 bars BEFORE the first 25bp close.
            if 1e4*row.d*(row.end/b[i,4]-1)<75-1e-8:
                continue
            if 1e4*row.d*(row.end/b[i+2,1]-1)<50-1e-8:
                continue
            count += 1
            usable += int(i in allowed)
        possible.append(count)
        earlier.append(usable)
    return np.array(possible),np.array(earlier)


def measure(market, m, b, trace, universe):
    rows = trace.loc[trace[m]!=0]
    a = ledger(b,rows.i,rows[m])
    e = pairing(b,universe,a)
    # Explicitly replace original 10 bp/side accounting with the shared 5+2 bp model.
    a = a[["i","s","day","t","close","entry","end","right","delayedRight","gross","hit","hitT"]].copy()
    e = e[["e","day","d","t","move","first","hit","hitT","hitLead","reason","possible","usable"]].copy()
    e["first_ms"] = b[e["first"].to_numpy(),0].astype("int64")+BAR
    e["before_min"] = (e.first_ms-e.hitT)/60000
    e["early"] = e.hit & (e.before_min>=10)
    assert not (e.early & (e.usable==0)).any()
    assert e.hit.sum()==a.hit.sum() and (e.before_min.dropna()>=5).all()
    a["early"] = a.hitT.isin(e.loc[e.early,"t"])
    assert a.early.sum()==e.early.sum()
    v=a.entry*(1+a.s*0.0002)
    w=a.end*(1-a.s*0.0002)
    a["net_bp"] = (10000*a.s*(w-v)-5*(v+w))/a.entry
    return a.assign(market=market,method=m),e.assign(market=market,method=m)


def summary(a,e):
    # Per-segment alert rows count by decision date, event rows by endpoint date.
    return dict(alerts=len(a),events=len(e),possible=(e.possible>0).sum(),available=(e.usable>0).sum(),
                hits=e.hit.sum(),early=e.early.sum(),early_rate=e.early.mean(),recall=e.hit.mean(),
                unmatched=(~a.hit).sum(),unmatched_rate=(~a.hit).mean(),accuracy=a.right.mean(),
                delayed_accuracy=a.delayedRight.mean(),mean_gross_bp=a.gross.mean(),mean_net_bp=a.net_bp.mean(),
                median_before_min=e.before_min.median() if e.hit.any() else np.nan)


def weight_matrix():
    rng=np.random.default_rng(202602)
    indices=((rng.integers(0,90,(10000,13))[:,:,None]+np.arange(7))%90).reshape(10000,-1)[:,:90]
    w=np.zeros((10000,90))
    np.add.at(w,(np.arange(len(w))[:,None],indices),1)
    return w


def gate(market, logs, weights):
    a,e=logs["A02"]
    old,ref=logs["Neutral"]
    assert np.array_equal(e.e,ref.e)
    diff=e.early.astype(int)-ref.early.astype(int)
    day=e.day.to_numpy()-275
    denom=weights@np.bincount(day,minlength=90)
    num=weights@np.bincount(day,weights=diff,minlength=90)
    delta=num[denom>0]/denom[denom>0]
    lo,hi=np.quantile(delta,[0.0125,0.9875])
    flags=dict(timing_ok=len(delta)>=9900 and lo>0, coverage_ok=e.hit.sum()>=ref.hit.sum(),
               volume_ok=len(a)<=1.05*len(old), count_ok=(~a.hit).sum()<=(~old.hit).sum(),
               rate_ok=(~a.hit).mean()<=(~old.hit).mean())
    return dict(market=market,early_delta=diff.mean(),lo=lo,hi=hi,valid=len(delta),**flags,
                alert_gate=all(flags.values()),net_positive=a.net_bp.mean()>0,
                direction_gate=all(flags.values()) and a.net_bp.mean()>0)


def write(dest, tables):
    dest.mkdir(parents=True,exist_ok=False)
    for name, rows in tables.items():
        f=pd.concat(rows,ignore_index=True) if isinstance(rows[0],pd.DataFrame) else pd.DataFrame(rows)
        # Keep round-trip numbers for score/threshold ties.
        data=f.to_csv(index=False,lineterminator="\n").encode()
        path=dest/(name+".csv")
        if name=="decisions":
            with path.with_suffix(".csv.gz").open("wb") as raw:
                with gzip.GzipFile(filename="",mode="wb",fileobj=raw,mtime=0) as gz:
                    gz.write(data)
        else:
            path.write_bytes(data)


def main(dest):
    if dest.exists():
        raise FileExistsError("Use a new output directory")
    tables={name:[] for name in ("decisions","alerts","events","summary","segments","folds",
                                 "coefficients","paired","overlap")}
    weights=weight_matrix()
    original=pd.read_csv(ROOT/"ref/alerts.csv")
    for k in ("bn","okx"):
        b,sigma,mask,frozen=snapshot(k)
        trace,folds,coef=estimate(k,b,sigma,mask,frozen)
        tables["decisions"].append(trace)
        tables["folds"].extend(folds)
        tables["coefficients"].extend(coef)
        universe=events(b)
        universe["possible"],universe["usable"]=opportunities(b,universe,trace.i)
        logs={}
        for m in METHODS:
            a,e=measure(k,m,b,trace,universe)
            logs[m]=(a,e)
            if m in BASE:
                z=original[(original.k==k)&(original.method==m)]
                np.testing.assert_array_equal(a[["i","s","hit"]].values,z[["i","s","hit"]].values)
            tables["alerts"].append(a)
            tables["events"].append(e)
            for side in (0,1,-1):
                aa=a if not side else a[a.s==side]
                ee=e if not side else e[e.d==side]
                tags=dict(market=k,method=m,side=side)
                tables["summary"].append(dict(**tags,**summary(aa,ee)))
                for seg in FOLDS:
                    x=aa[aa.day.between(seg,seg+29)]
                    y=ee[ee.day.between(seg,seg+29)]
                    tables["segments"].append(dict(**tags,seg=seg,**summary(x,y)))
        tables["paired"].append(gate(k,logs,weights))
        candidate=logs["A02"][1]
        for m in BASE:
            ref=logs[m][1]
            shared=candidate.hit&ref.hit
            gain=(candidate.before_min-ref.before_min)[shared]
            for label in ("early","hit"):
                x,y=candidate[label],ref[label]
                tables["overlap"].append(dict(market=k,baseline=m,metric=label,both=(x&y).sum(),
                    added=(x&~y).sum(),lost=(~x&y).sum(),neither=(~x&~y).sum(),
                    gain10_shared_hits=(gain>=10).sum(),loss10_shared_hits=(gain<=-10).sum(),
                    same_time_shared_hits=(gain==0).sum()))
    write(dest,tables)
    print(pd.DataFrame(tables["paired"]).to_string(index=False))


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--output",required=True,type=Path)
    main(parser.parse_args().output)
