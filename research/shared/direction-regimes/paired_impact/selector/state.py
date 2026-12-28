"""Before pricing: partition all locked L times at the previously defined quiet close, including F."""
from pathlib import Path
import sys
import numpy as np
import pandas as pd
from ..base import START,M,save,inputs,check
from ..independent import verify_files
from .choose import HOME,PRIOR
from .measure import votes


def build(minutes,dest):
    p,_ = inputs(minutes)
    roster,_ = votes()
    history = pd.read_csv(PRIOR/"locked/state.csv.gz").set_index("t")
    starts = roster[roster.clock=="L"]
    rows = []
    for r in starts.itertuples():
        i = (r.t-START)//M
        last = int(history.loc[r.t,"distance"])
        # Derive most recent Q using the integer tick definition on every visible window.
        span = lambda k:p[i-k-10:i-k+1]
        def narrow(k):
            a = span(k)
            return (a[:,1].max()-a[:,2].min())*500<=a[:,2].min()
        check(not narrow(0) and next(k for k in range(1,6) if narrow(k))==last,"quiet interval")
        ref = int(p[i-last,3])
        leg = p[i-last+1:i+1]
        close = int(leg[-1,3])
        hi,lo = int(leg[:,1].max()),int(leg[:,2].min())
        sign = int(np.sign(close-ref)) if abs(close-ref)*500>=ref else 0
        touched = (hi-ref)*500>=ref or (ref-lo)*500>=ref
        state = "outside" if sign else "returned" if touched else "inside"
        rows.append(dict(t=r.t,window=r.window,minutes=last,prior=ref,high=hi,low=lo,close=close,
                         move=sign,touched=touched,state=state))
    df = pd.DataFrame(rows)
    old = pd.read_csv(PRIOR/"before/earlier.csv.gz")
    z = old[old.clock=="L"].merge(df,on=["t","window","prior","close"],validate="1:1")
    check(len(z)==sum(old.clock=="L") and (z.touched==z.at_decision).all() and
          (z.opposite_at_close==(z.move*z.d==-1)).all() and (z.age_min==z.minutes).all(),"earlier states")
    save(df,dest)
    print(df.groupby(["window","state"]).size().to_string())


def verify():
    verify_files(HOME,"CHOICES")
    h = pd.read_csv(HOME/"states.csv")
    width = (h.prior+499)//500
    tag = np.where((h.close-h.prior).abs()>=width,"outside",
                   np.where((h.high-h.prior>=width)|(h.prior-h.low>=width),"returned","inside"))
    check((tag==h.state).all() and (np.sign(h.close-h.prior)*(tag=="outside")==h.move).all(),"state")
    return h


def run(report,out):
    h = verify()
    raw = pd.read_csv(report/"ledger.csv.gz")
    sub = raw[(raw.clock=="L")&raw.method.isin(["MM","FF"])&raw.lag.isin([180,360])]
    z = sub.merge(h,on=["window","t"],validate="m:1")
    check(len(z)==len(sub) and set(z.t)==set(h.t),"all L calls")
    z = z.assign(n=1,with_move=z.d*z.move==1,against_move=z.d*z.move==-1,
                 clean_early=z.early&~z.touched)
    keys = ["window","method","lag"]
    fields = ["n","with_move","against_move","right","pre_move","first_correct","first_opposite",
              "early","clean_early","positive","stress_positive","missing","flat"]
    g = z.groupby(keys+["state"])
    ans = g[fields].sum().join(g[["net_bp","stress_bp"]].mean()).reset_index()
    ans["accuracy"] = ans.right/ans.n
    ans["unresolved_first"] = ans.n-ans.first_correct-ans.first_opposite
    truth = pd.read_csv(report/"summary.csv")
    truth = truth[(truth["mode"]=="first")&truth.group.eq("all")&truth.clock.eq("L")&
                  truth.lag.isin([180,360])&truth.method.isin(["MM","FF"])].set_index(keys)
    for field in set(fields)&set(truth.columns):
        pd.testing.assert_series_equal(ans.groupby(keys)[field].sum(),truth[field].sort_index(),
                                       check_dtype=False,check_exact=True)
    save(ans,out)
    print(ans[["window","method","lag","state","n","against_move","right","early","clean_early"]].to_string(index=False))


if __name__=="__main__":
    {"build":build,"run":run}[sys.argv[1]](*map(Path,sys.argv[2:]))
