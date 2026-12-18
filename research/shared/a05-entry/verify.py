"""Independent reconstruction without the boundary and forecast modules."""
from pathlib import Path
import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
D = 288


def read(path):
    return pd.read_csv(path, float_precision="round_trip")


def approx(x, y):
    assert abs(x-y) < 1e-7, (x,y)


def audit(venue, file, width):
    b = np.fromfile(ROOT/file, dtype="<f8").reshape(-1,width)
    c = b[:,4]
    issued = read(HERE.parent/"w03-abstain/results/scored.csv.gz")
    issued = issued[issued.venue == venue].sort_values("i")
    j, s = issued.i.to_numpy(), issued.Neutral.to_numpy()
    vol = np.sqrt(np.mean(np.log(c[j[:,None]+np.arange(-11,1)]/
                                  c[j[:,None]+np.arange(-12,0)])**2, axis=1))
    step = s*(c[j+1]-c[j])/(vol*c[j])
    states = np.where(step < -.5, "pulled", np.where(step > .5, "advanced","middle"))
    calls = read(HERE/"results/calls.csv")
    f = calls[calls.venue == venue]
    assert np.array_equal(j[j>=155*D], f.i)
    for row in f.itertuples():
        i, d = row.i, row.s
        at = j.searchsorted(i)
        old = (j >= i-60*D) & (j+12 < i)
        same = states[old] == states[at]
        assert (s[at],states[at],old.sum(),same.sum()) == (d,row.state,row.n,row.similar)
        assert j[old][-1]+12 == row.last_label < i
        assert row.t == b[i,0]+300000 and row.decision_ms == b[i+1,0]+300000
        assert row.entry == b[i+2,1] and row.finish == c[i+12] and row.late_entry == b[i+3,1]
        assert row.no_chase == (d*(c[i+1]-c[i]) <= 0)
        approx(row.vol,vol[at])
        for name in ("Frozen","Reset","Response","p_minus5","p_plus5","low_cost","high_cost"):
            shift = int(name != "Frozen")
            anchor = c[i+shift]
            history = s[old]*(c[j[old]+12]-c[j[old]+shift])/c[j[old]+shift]/vol[old]
            good = history > 0
            if len(history)<30 or good.all() or not good.any():
                assert not getattr(row,name) and np.isnan(getattr(row,name+"_bound"))
                continue
            # Reconstruct the shrunk distribution directly from pseudo totals.
            n, positive, up, down = len(history), good.sum(), history[good].sum(), history[~good].sum()
            if name not in ("Frozen","Reset"):
                positive = (same & good).sum()+30*positive/n
                up = history[same & good].sum()+30*up/n
                down = history[same & ~good].sum()+30*down/n
                n = same.sum()+30
            p = min(1,max(0,positive/n+{"p_minus5":-.05, "p_plus5":.05}.get(name,0)))
            y1 = anchor*(1+d*vol[at]*up/positive)
            y0 = anchor*(1+d*vol[at]*down/(n-positive))
            fee, slip = {"low_cost":(2,0),"high_cost":(10,5)}.get(name,(5,2))
            def value(x, y):
                buy, sell = (x,y) if d == 1 else (y,x)
                return sell*(1-slip/1e4)*(1-fee/1e4)-buy*(1+slip/1e4)*(1+fee/1e4)
            def ev(x):
                return p*value(x,y1)+(1-p)*value(x,y0)
            edge = getattr(row,name+"_bound")
            approx(ev(edge), 0)
            assert getattr(row,name) == (ev(c[i+1])>0)
            if name in ("Frozen","Reset","Response"):
                approx(getattr(row,name+"_p"),p)
                approx(getattr(row,name+"_expected_bp"),ev(c[i+1])*1e4/c[i+1])
                pv = getattr(row,name+"_p_required")
                approx(pv*value(c[i+1],y1)+(1-pv)*value(c[i+1],y0),0)
    m = f[f.phase=="main"]
    for r in read(HERE/"results/total.csv").itertuples():
        if r.venue != venue:
            continue
        x = f[f.phase == r.phase]
        keep = x[r.method]
        gross = x.s*(x.finish/x.entry-1)
        a,t = {"low_cost":(2,0),"high_cost":(10,5)}.get(r.method,(5,2))
        pnl = gross*1e4-(1+x.finish/x.entry)*(a+t)+a*t*gross/1e4
        approx(r.per_call_bp, (keep*pnl).mean())
        assert r.skipped_positive == ((pnl>0)&~keep).sum()
        assert r.skipped_nonpositive == ((pnl<=0)&~keep).sum()
        assert r.early == (x.early & keep).sum()
    diff = (m.Response.astype(int)-m.Frozen.astype(int))*m.net_bp
    daily = diff.groupby(m.i//D-275).agg(["sum","size"]).reindex(range(90),fill_value=0).to_numpy()
    sums = np.vstack([np.zeros(2),np.cumsum(np.tile(daily,(2,1)),axis=0)])
    starts = np.random.default_rng(190505).integers(90,size=(10000,13))
    ends = starts+7
    ends[:,-1] -= 1
    num,den = (sums[ends]-sums[starts]).sum(1).T
    ref = read(HERE/"results/tests.csv").set_index("venue").loc[venue]
    lo, hi = np.percentile(num[den>0]/den[den>0],[1.25,98.75])
    approx(ref.delta,diff.mean())
    approx(ref.lo,lo)
    approx(ref.hi,hi)
    print("PASS",venue,len(f),"calls, both price inequalities, scenarios and paired test")


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Assertions required")
    audit("bn", "binance.bin", 10)
    audit("okx", "okx.bin", 9)
