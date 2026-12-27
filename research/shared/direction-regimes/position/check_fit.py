"""Independent recomputation from the zipped day files and decimal-decoded minute candles."""
import json
from hashlib import sha256
from pathlib import Path
import sys
import numpy as np
import pandas as pd

from near.archive import pinned, check
from premium.files import dump, require_files
from first_move.verify_fit import raw, expected_clocks, bounds, BASE, MINUTE, D
from .source import ROOT, verify

PARENT = ROOT.parent
STEP = 300000
FIELDS = ("strength r15 f15 r1 f1 r30 f30 oi oi_ret oi_flow crowd accounts_gap size_gap").split()
MODELS = {"C": 7, "M": 10, "X": 13}


def decode(cache):
    sources = pd.read_csv(ROOT/"sources.csv")
    cal = pd.date_range("2023-07-30","2026-11-30",freq="D")
    check(list(sources.day) == list(cal.strftime("%Y-%m-%d")), "days")
    matrix = np.full((len(cal)*288,4),np.nan)
    units = []
    for block, src in enumerate(sources.itertuples()):
        if src.status != "ok":
            raise ValueError("unexpected missing calendar day")
        z = cache / ("BTCUSDT-metrics-" + src.day + ".zip")
        check(sha256(z.read_bytes()).hexdigest() == src.sha256, src.day)
        table = pd.read_csv(z,float_precision="round_trip")
        t = pd.to_datetime(table.create_time,format="%Y-%m-%d %H:%M:%S",utc=True).astype("int64")
        start = cal[block].value
        check(((t-start) % (STEP*1000000) == 0).all() and table.symbol.eq("BTCUSDT").all(), src.day)
        n = ((t-start)//(STEP*1000000)).to_numpy()
        check(min(n)>=0 and max(n)<288,"day boundary")
        x = table[["sum_open_interest","count_toptrader_long_short_ratio",
                   "sum_toptrader_long_short_ratio","count_long_short_ratio"]].to_numpy(float)
        dup = t.duplicated(False).to_numpy()
        bad = ~np.isfinite(x).all(1) | (x<=0).any(1)
        use = ~dup & ~bad
        matrix[288*block+n[use]] = x[use]
        units.append([len(x), (np.diff(n)<0).sum(),288-len(set(n)), len(set(n[dup])), bad.sum(),use.sum()])
    origin = int(cal[0].value//1000000)
    actual = pd.read_csv(ROOT/"availability/days.csv")
    check(np.array_equal(np.array(units),actual.iloc[:,1:].values), "daily counts")
    return matrix, origin


def clocks(market):
    # Regenerate the training universe, including those that receive no old model score.
    hist = pd.read_csv(ROOT/"locked/training.csv.gz")
    start = int(pd.Timestamp("2023-12-01").value//1000000)
    held = pd.read_csv(ROOT/"locked/votes.csv.gz")
    check(held.t.is_unique and hist.t.is_unique, "unique rows")
    for panel in ("H","P"):
        candidates = {t:d for t,d in expected_clocks(panel).items() if t>=start}
        a = held[held.panel==panel]
        check(dict(zip(a.t,a.O,strict=True))==candidates, "roster from older sources")
        check(a.t.diff().dropna().min()>=60*MINUTE, "prior cooldown")
    blocks = pd.date_range("2023-12-01","2026-12-01",freq="6MS").asi8//1000000
    check(set(blocks[:-1])==set(hist.block)==set(held.block),"registered folds")
    for left,right in zip(blocks[:-1],blocks[1:],strict=True):
        check(held.loc[held.block==left,"t"].between(left,right-1).all(),"out of time")
        for panel,step,off in [("H",30,0),("P",15,7)]:
            times = np.arange(bounds(left)+off*MINUTE,left-D,step*MINUTE)
            times = times[times+37*MINUTE<=left-D]
            i = (times-BASE)//MINUTE
            live = (market[i[:,None]+np.arange(-15,37),4]>0).all(1)
            hi = market[i[:,None]-np.arange(1,11),1].max(1)
            lo = market[i[:,None]-np.arange(1,11),2].min(1)
            sub = hist[(hist.panel==panel)&(hist.block==left)]
            check(np.array_equal(sub.t, times[live & (hi*1000 <= lo*1002)]), "training universe")
    return hist,held


def check_old(hist, held):
    # Both scores were produced by rolling models, before this study. Verify disclosure lags.
    h = pd.read_csv(pinned("locked/calls.csv.gz"),index_col="t").G
    p = pd.read_csv(PARENT/"premium/locked/actions.csv.gz",index_col="t").P
    meta = pd.read_csv(PARENT/"fits/training.csv")
    check((meta.last_outcome<meta.start).all() and (meta.cutoff<meta.start).all(),"G metadata")
    specs = json.loads((PARENT/"premium/locked/weights.json").read_text())
    for start, items in specs.items():
        check(items["P"]["last_label_close"]<int(start)-D, "upstream P fitting")
    for group in (hist,held):
        for side, ref in [("H",h),("P",p)]:
            part=group[group.panel==side]
            values=ref.reindex(part.t).fillna(0).to_numpy()
            check(np.array_equal(values,part.orig) and np.array_equal(np.sign(values),part.O),"old margin")


def one_table(frame, market, grid, origin, delay):
    t = frame.t.to_numpy()
    d = frame.O.to_numpy()
    anchor = t - t%STEP - (10+delay)*MINUTE
    i = (t-BASE)//MINUTE
    a = (anchor-BASE)//MINUTE
    k = (anchor-origin)//STEP
    check(min(k)>=6 and max(k)<len(grid) and max(i)<len(market),"all indices in bounds")
    check(np.array_equal(frame["asof"],anchor),"timestamp")
    price_ok = np.ones(len(t),bool)
    metric_ok = np.ones(len(t),bool)
    for j in range(7):
        metric_ok &= np.isfinite(grid[k-j,0])
    for j in range(1,31):
        price_ok &= market[a-j,4]>0
    check(np.array_equal(frame.metrics,metric_ok) and np.array_equal(frame.prices,price_ok),"coverage masks")
    # Returns and flow totals computed in chronological prefixes with no future lookup.
    def window(stop,width):
        change = (market[stop-1,3]/market[stop-width,0]-1)*1e4
        buys = sum(market[stop-j,5] for j in range(1,width+1))
        size = sum(market[stop-j,4] for j in range(1,width+1))
        return change, ((buys*2-size)/np.maximum(1,size))
    r1,f1 = window(i+1,1)
    r15,f15 = window(i,15)
    r30,f30 = window(a,30)
    u = np.log(grid[k,0])-np.log(grid[k-6,0])
    rlo, rhi = grid[k-6,1:], grid[k,1:]
    delta = 2*(rhi-rlo) / ((rhi+1)*(rlo+1))
    acct,pos,all_users = delta.T
    x = np.column_stack([abs(frame.orig)/100000000, d*r15,d*f15,d*r1,d*f1,d*r30,d*f30,
                         u,d*r30*u,d*f30*u,d*all_users,d*(acct-all_users),d*(pos-acct)])
    x[~metric_ok,7:] = np.nan
    ref = frame[FIELDS].to_numpy()
    check(np.allclose(ref,x,atol=4e-11,rtol=1e-12,equal_nan=True),"independent features")
    return x, metric_ok & price_ok, float(np.nanmax(abs(ref-x)))


def classify(z,y):
    # Separate solver. Minimize Bernoulli loss with the same slope penalty via Newton steps.
    from scipy.special import expit
    X = np.column_stack([np.ones(len(z)),z])
    b = np.zeros(X.shape[1])
    h = np.diag(np.r_[0., np.repeat(100., z.shape[1])])
    for _ in range(32):
        p = expit(X@b)
        g = X.T@(p-y) + h@b
        if abs(g).max()<1.e-9:
            return b
        hessian = X.T @ ((p*(1-p))[:,None]*X)+h
        b -= np.linalg.solve(hessian,g)
    raise ValueError("fit did not converge")


def audit(cache, market_path, target):
    verify("LOCK","SOURCES","AVAIL")
    require_files("LOCK")
    grid,origin = decode(cache)
    m = raw(market_path)
    tr,te = clocks(m)
    check_old(tr,te)
    x,valid,err = one_table(tr,m,grid,origin,0)
    used = valid & tr.O.ne(0).values
    check(np.array_equal(used,tr.used), "inclusion")
    i = (tr.t.values-BASE)//MINUTE
    ends = np.stack([np.sign(m[i+lag+30,0]-m[i+lag,0]) for lag in [3,6]])
    y = np.array([(ends==sign*tr.O.values).all(0)&used for sign in [1,-1]]).T.astype(int)
    check(np.array_equal(y,tr[["support","oppose"]]),"training labels")
    tests = {}
    features = pd.read_csv(ROOT/"locked/features.csv.gz")
    for name,lag in [("X",0),("L",15),("Z",1440)]:
        q = features[features.version==name].set_index("t").loc[te.t].reset_index()
        check(np.array_equal(q[["O","block","orig"]],te[["O","block","orig"]]),"versions")
        a,ok,e = one_table(q,m,grid,origin,lag)
        err = max(err,e)
        tests[name]=(a,ok)
    s = json.loads((ROOT/"locked/fits.json").read_text())
    check(len(s["fits"])==24,"all groups")
    beta_err = 0.
    models, forecasts, margin_unit, changes = 0,0,0,0
    covered = set()
    for model in s["fits"]:
        b,side,panel = model["block"], model["side"],model["panel"]
        def mask(frame):
            return ((frame.panel==panel)&(frame.block==b)&(frame.O==side)).to_numpy()
        take = used & mask(tr)
        out = mask(te)
        check(not covered.intersection(te.t[out]), "disjoint")
        covered.update(te.t[out])
        check(take.sum()==model["n"] and model["n"]>=200 and not model["skip"], "enough examples")
        check(tr.t[take].max()+37*MINUTE==model["last_close"]<=b-D, "isolation")
        check(list(y[take].sum(0)) == model["positive"], "group targets")
        u,v = np.percentile(x[take], [.5,99.5], axis=0)
        section = np.clip(x[take],u,v)
        mu,sd = section.mean(axis=0),section.std(axis=0)
        sd[sd==0]=1.
        for key,values in zip(["lower","upper","mean","scale"],[u,v,mu,sd],strict=True):
            np.testing.assert_allclose(model[key],values,atol=5e-11,rtol=1e-11)
        z = (section-mu)/sd
        for method,cols in MODELS.items():
            weights = np.array([classify(z[:,:cols],label) for label in y[take].T])
            models += 2
            beta_err=max(beta_err,float(abs(weights-model[method]).max()))
            for setting in (["X","L","Z"] if method=="X" else [method]):
                cov,available=tests[setting if method=="X" else "X"]
                xs=(np.clip(cov[out],u,v)-mu)/sd
                base = np.column_stack([np.ones(out.sum()),xs[:,:cols]])
                logit = (base@weights.T)
                margin = np.where(available[out],np.rint(1e8*(logit[:,0]-logit[:,1])),0).astype(int)
                check(np.array_equal(available[out],te.loc[out,setting+"_used"]),"fallback")
                discrepancy=abs(margin-te.loc[out,setting+"_margin"].values)
                margin_unit=max(margin_unit,int(discrepancy.max()))
                changes+=int(sum(np.where(margin<0,-side,side)!=te.loc[out,setting].values))
                forecasts+=int(out.sum())
    check(len(covered)==len(te) and forecasts==5*len(te) and models==144,"complete")
    check(changes==0 and beta_err<1e-5,"independent refit failed")
    dump(dict(published_days=len(grid)//288, minutes=len(m),training=len(x),used=int(used.sum()),
              holds=len(te), all_variants=forecasts, fits=models, max_input_error=err,
              max_coefficient_error=beta_err, max_rounding_units=margin_unit,
              direction_differences=changes),target)


if __name__=="__main__":
    audit(*map(Path,sys.argv[1:]))
