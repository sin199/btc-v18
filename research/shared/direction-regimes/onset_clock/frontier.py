"""Post-lock diagnostic, not a new signal. Bound what deletion alone could ever repair."""
from fractions import Fraction
from pathlib import Path
import sys
import numpy as np
import pandas as pd
from .source import check,load,save,START,M,ROOT


def best(a,b,c,k):
    """a = both correct, b = only fast, c = only slow. Others give no credit."""
    use = min(k,a)
    return use+min((k-use)//2,b,c)


def need_good(n):
    return (7*n+9)//10


def perfect_added(a,b,c,total,n):
    """Minimum new double-hits with freedom to discard any existing calls."""
    threshold = need_good(n)
    return max(0,n-total,threshold-a-min(b,c),2*threshold-n-a)


def count(rows):
    both = int((rows.fast & rows.slow).sum())
    return both,int(rows.fast.sum())-both,int(rows.slow.sum())-both,len(rows)


def possibilities(group,minimum):
    a,b,c,n = count(group)
    counts = [(j,best(a,b,c,j)) for j in range(minimum,n+1)]
    max70 = max([j for j,right in counts if right>=need_good(j)],default=0)
    return counts,max70


def near_target(g,months):
    floor = months*20
    per_side = 100 if months==30 else 1
    lo = g[g.direction==1]
    sh = g[g.direction==-1]
    along,lg = possibilities(lo,per_side)
    ashort,sg = possibilities(sh,per_side)
    all_options,pooled = possibilities(g,1)
    pooled_rates = [Fraction(v,k) for k,v in all_options if k>=floor]
    side_rates = [min(Fraction(l,a),Fraction(s,b)) for a,l in along for b,s in ashort if a+b>=floor]
    series = [count(x) for x in (g,lo,sh)]
    good = min(perfect_added(*series[1],k)+perfect_added(*series[2],floor-k)
               for k in range(per_side,floor-per_side+1))
    return dict(months=months,keep_at_least=floor,min_side=per_side,
                n=len(g),right_180=int(g.fast.sum()),right_360=int(g.slow.sum()),
                all_min_rate_upper=float(max(pooled_rates)) if pooled_rates else np.nan,
                both_side_min_rate_upper=float(max(side_rates)) if side_rates else np.nan,
                most_at_70=pooled,long_at_70=lg,short_at_70=sg,
                most_at_70_by_side=(lg+sg if lg and sg else 0),hypothetical_new_both=perfect_added(*series[0],floor),
                hypothetical_new_both_by_side=good)


def control(book):
    frame = pd.read_csv(ROOT/"locked/selected.csv")
    ix = (frame.t.values-START)//M
    frame["flag"] = 0
    for col,d in [("fast",3),("slow",6)]:
        sig = frame.direction.values
        a,b = book[ix+d],book[ix+d+30]
        frame[col] = (a[:,4]>0)&(b[:,4]>0)&((b[:,0]-a[:,0])*sig>0)
        frame[col+"_opp"] = (a[:,4]>0)&(b[:,4]>0)&((b[:,0]-a[:,0])*sig<0)
    return frame


def raw(ledger):
    data = pd.read_csv(ledger)
    data = data[(data.used==1)&data.method.isin(["K","V","C","H"])]
    keys = ["window","method","t","direction","flag"]
    fast,slow = [data[data.lag==lag].set_index(keys) for lag in [180,360]]
    check(fast.index.is_unique and fast.index.equals(slow.index),"ledger pairing")
    out = fast.index.to_frame(index=False).rename(columns={"method":"clock"})
    for name,g in [("fast",fast),("slow",slow)]:
        out[name] = g.right.values
        out[name+"_opp"] = out.direction.values*g.return_side.values<0
    return out


def frontier(frame):
    rows = []
    for (w,m),g in frame.groupby(["window","clock"]):
        months = 30 if w=="primary" else 6
        for label in ["observed","all_flags_correct"]:
            table = g.copy()
            if label=="all_flags_correct":
                table.loc[table.flag==1,["fast","slow"]] = True
            rows.append(dict(window=w,method=m,case=label,flagged=g.flag.sum(),**near_target(table,months)))
    return pd.DataFrame(rows)


def calibration(frame):
    scores = pd.read_csv(ROOT/"locked/states.csv.gz",usecols=["t","clock","score","reason","window","direction"])
    current = scores[scores.reason=="send"]
    matched = frame[frame.clock!="H"].merge(current,on=["window","t","clock","direction"],validate="1:1")
    check(len(matched)==len(current),"direction lock")
    rows = []
    for (w,arm),g in matched.groupby(["window","clock"]):
        for name,part in [("all",g),("long",g[g.direction==1]),("short",g[g.direction==-1])]:
            pred = part.score.abs()/1e8
            both = int((part.fast & part.slow).sum())
            neither = int((~part.fast & ~part.slow).sum())
            opposite = int((part.fast_opp & part.slow_opp).sum())
            n = len(part)
            check(n+both-neither==part.fast.sum()+part.slow.sum() and opposite<=neither,"margin")
            margin = (both-opposite)/n
            rows.append(dict(window=w,method=arm,group=name,n=n,both=both,neither=neither,
                             both_strict_opposite=opposite,right_average=(n+both-neither)/(2*n),
                             observed_margin=(both-neither)/n,observed_strict=margin,
                             forecast_margin=pred.mean(),difference=pred.mean()-margin,
                             max_forecast=pred.max(),at_least_40=int((pred>=.4).sum()),
                             implied_if_calibrated=(1+pred.mean())/2))
    return pd.DataFrame(rows)


def run(mode,source,dest):
    if mode=="bars":
        frame = control(load(source,"perp.npy"))
    else:
        check(mode=="trades","use bars or trades")
        frame = raw(source)
    dest.mkdir(exist_ok=False,parents=True)
    table = frontier(frame)
    if mode=="bars":
        table = table[table.case=="observed"].drop(columns=["flagged"])
    save(table,dest/"capacity.csv")
    save(calibration(frame),dest/"margin.csv")
    print(table.query('case=="observed"').to_string(index=False))


if __name__=="__main__":
    run(sys.argv[1],*map(Path,sys.argv[2:]))
