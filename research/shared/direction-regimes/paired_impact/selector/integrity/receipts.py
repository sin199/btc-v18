"""No fallback. Compare first prints with official opens conditional on whether either existed."""
from pathlib import Path
import sys
import numpy as np
import pandas as pd
from onset_clock.measurement import cash
from ...base import check,save,dump
from ...independent import Funding,verify_files
from ..choose import HOME
from ..measure import source


def evaluate(a,b,x,y,side):
    charges = cash(x,y,a,b,side)
    movement = np.sign(y-x)*charges["priced"]
    return dict(right=movement*side==1,valid=charges["priced"],net=charges["net_bp"],
                funded=charges["funded"],stress=charges["stress_bp"])


def run(extra,report,out):
    verify_files(HOME,"CHECKS")
    obs = source(extra)
    obs = obs[obs.lag.isin([180,360])].copy().reset_index(drop=True)
    book = pd.read_csv(HOME/"official.csv").set_index("time").open_cents
    t = (obs.t+obs.lag*1000).to_numpy()
    px,py = book.loc[t].to_numpy(),book.loc[t+1800000].to_numpy()
    d = obs.d.to_numpy()
    arrays = dict(kline=(t,t+1800000,px,py),
                  common_time=(t,t+1800000,obs.entry.to_numpy(),obs.end.to_numpy()),
                  trade=(obs.entry_ms.to_numpy(),obs.end_ms.to_numpy(),obs.entry.to_numpy(),obs.end.to_numpy()))
    fund = Funding()
    compared = 0
    # Compare valuation at scheduled times and observed print timestamps separately.
    for tag,(a,b,x,y) in arrays.items():
        fields = evaluate(a,b,x,y,d)
        for k,v in fields.items():
            obs[tag+"_"+k] = v
        rows = [fund.result(int(s),int(p),int(e),int(q),int(direction))
                for s,e,p,q,direction in zip(a,b,x,y,d,strict=True)]
        for key,other in [("valid","priced"),("net","net_bp"),("stress","stress_bp"),
                          ("funded","funded"),("right","right")]:
            ref = np.array([o[other] for o in rows],dtype=float)
            np.testing.assert_allclose(fields[key],ref,rtol=1e-12,atol=1e-10,equal_nan=True)
        compared += len(rows)
    obs = obs.assign(kline_in=px,kline_out=py,entry_changed=px!=obs.entry,end_changed=py!=obs.end,
                     successful_change=obs.trade_right&~obs.kline_right,
                     lost_change=~obs.trade_right&obs.kline_right,
                     crossing_change=obs.trade_funded!=obs.common_time_funded,
                     entry_wait=np.where(obs.entry>0,obs.entry_ms-t,np.nan),
                     end_wait=np.where(obs.end>0,obs.end_ms-t-1800000,np.nan))
    obs["n"] = 1
    key = ["window","clock","method","lag"]
    diffs = ["entry_changed","end_changed","successful_change","lost_change","crossing_change"]
    counts = ["n",*diffs,"kline_valid","kline_right","trade_valid","trade_right",
              "common_time_funded","trade_funded"]
    means = ["kline_net","common_time_net","trade_net","kline_stress","trade_stress"]
    g = obs.groupby(key)
    z = g[counts].sum().join(g[means].mean())
    m = pd.read_csv(HOME/"minute.csv").set_index(key)
    y = pd.read_csv(report/"summary.csv")
    r = y[(y["mode"]=="first")&(y.group=="all")&y.lag.isin([180,360])].set_index(key)
    for field,frame,k in (("n",m,"n"),("kline_right",m,"right"),("trade_valid",r,"priced"),
                          ("trade_right",r,"right"),("trade_net",r,"net_bp"),("trade_stress",r,"stress_bp")):
        np.testing.assert_allclose(z[field],frame.loc[z.index,k],atol=1e-10,rtol=1e-12)
    diff = obs[obs[diffs].any(axis=1)]
    keep = [*key,"t","d","kline_in","kline_out","entry","end","entry_wait","end_wait",
            "kline_right","trade_right",*means,*diffs]
    rows = obs.drop_duplicates(["t","lag"])
    check(len(rows)==2921*2,"unique anchor counts")
    summary = dict(independent_amount_checks=compared,distinct_pairs=len(rows),
             differing_entries=int(rows.entry_changed.sum()),differing_ends=int(rows.end_changed.sum()),
             missing_kline=int((~rows.kline_valid).sum()),missing_raw=int((~rows.trade_valid).sum()),
             event_count_changed=int(rows.crossing_change.sum()),audit_mismatches=0)
    out.mkdir(parents=True,exist_ok=False)
    save(z.reset_index(),out/"summary.csv")
    save(diff[keep].sort_values(key+["t"]),out/"differences.csv")
    dump(summary,out/"audit.json")
    print(summary)


if __name__=="__main__":
    run(*map(Path,sys.argv[1:]))
