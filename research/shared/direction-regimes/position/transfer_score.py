"""Descriptive selection transport only, using one-minute opens in every group."""
from pathlib import Path
import sys
import numpy as np
import pandas as pd

from near.archive import check
from near.inputs import csv,MIN
from premium.files import START
from first_move.train import candles
from .source import ROOT,verify

METRICS = ["orig_ok","new_ok","changed","saved","broke","dead","flat","unpriced","unresolved"]
CELL = ["panel","window","lag","block","O","band","selected"]


def summarize(f,keys):
    fields = f.groupby(keys,as_index=False)[["n",*METRICS]].sum()
    fields["delta"] = fields.new_ok-fields.orig_ok
    fields["original_rate"] = fields.orig_ok/fields.n
    fields["new_rate"] = fields.new_ok/fields.n
    fields["change_rate"] = fields.changed/fields.n
    fields["delta_rate"] = fields.delta/fields.n
    check((fields.saved-fields.broke==fields.delta).all(), "net corrections")
    return fields


def match(cells):
    rows = []
    for (p,w,d),g in cells.groupby(["panel","window","lag"]):
        keys = ["block","O","band"]
        yes,no = [g[g.selected==k].set_index(keys) for k in (1,0)]
        matched = yes.index.intersection(no.index)
        r = dict(panel=p,window=w,lag=d,selected=yes.n.sum(),paired=yes.loc[matched,"n"].sum(),
                 matched_cells=len(matched),all_cells=len(yes))
        for name,src in (("selected",yes),("other",no)):
            for var in ["original_rate","new_rate","change_rate","delta_rate"]:
                r[name+"_"+var]=np.average(src.loc[matched,var],weights=yes.loc[matched,"n"])
        rows.append(r)
    return pd.DataFrame(rows)


def run(market,dest):
    verify("EXPANDED","RESULTS","TRANSFER_GRADE")
    train = pd.read_csv(ROOT/"expanded/predictions.csv.gz")
    prior = pd.read_csv(ROOT/"results/ledger.csv.gz").query("model in ['O','X']")
    bars = candles(market)
    payments,checks = [],[]
    for d in (3,6):
        i = (train.t.values-START)//MIN+d
        a,b = bars[i],bars[i+30]
        observed = (a[:,4]>0)&(b[:,4]>0)
        side = np.where(observed, np.sign(b[:,0]-a[:,0]),0)
        before = train.O.eq(side)
        after = train.X.eq(side)
        changed = train.O.ne(train.X)
        f = train.assign(lag=60*d,n=1,orig_ok=before,new_ok=after,changed=changed,
                         saved=after&~before,broke=before&~after,dead=train.status.ne("ok"),
                         flat=observed&(a[:,0]==b[:,0]),unpriced=~observed,unresolved=changed&(side==0))
        payments.append(f)
        for model,field in (("O","orig_ok"),("X","new_ok")):
            current = f[f.selected==1]
            rows = prior[(prior.model==model)&(prior.lag==60*d)]
            g = current.merge(rows[["t","right"]],on="t",validate="1:1")
            check(len(g)==len(current)==len(rows),"tick overlap")
            for (p,w),h in g.groupby(["panel","window"]):
                checks.append(dict(panel=p,window=w,model=model,lag=60*d,n=len(h),
                                   minute=int(h[field].sum()),trades=int(h.right.sum()),
                                   mismatch=int(h[field].ne(h.right).sum())))
    g = pd.concat(payments,ignore_index=True)
    dest.mkdir()
    cells = summarize(g,CELL)
    key = ["panel","window","lag","selected"]
    csv(cells,dest/"cells.csv")
    csv(summarize(g,key+["O","band"]),dest/"bands.csv")
    csv(summarize(g,key+["O"]),dest/"sides.csv")
    summary = summarize(g,key)
    csv(summary,dest/"summary.csv")
    csv(pd.DataFrame(checks),dest/"prices.csv")
    m = match(cells)
    csv(m,dest/"matched.csv")
    print(summary.to_string(index=False))
    print(m.to_string(index=False))


if __name__=="__main__":
    run(*map(Path,sys.argv[1:]))
