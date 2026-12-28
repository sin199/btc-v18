"""Cross-check matched legs, waiting, call overlap and the older H cohort."""
from hashlib import sha256
import json
from pathlib import Path
import sys
import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent


def validate(results,dest):
    log = pd.read_csv(results/"ledger.csv.gz")
    old_file = HERE.parent/"position/results/ledger.csv.gz"
    if sha256(old_file.read_bytes()).hexdigest()!="04dc2cc07de279ed47fa9abaf296440d9c61357c0f0dec09fc4922aeb6cab661":
        raise RuntimeError("legacy ledger")
    old = pd.read_csv(old_file)
    previous = old[(old.panel=="H")&(old.model=="O")].set_index(["window","t","lag"]).sort_index()
    present = log[(log.method=="H")&log.lag.isin([180,360])].set_index(["window","t","lag"]).sort_index()
    cols = ["entry","end","first_side","pre_sec","hit_sec","right","early","funded","direction",
            "net_bp","gross_bp","stress_bp","funding_bp"]
    pd.testing.assert_frame_equal(previous[cols],present[cols],atol=1e-9,rtol=0,check_dtype=False)
    report = {"legacy_quotes":len(present)}
    all_sent = log[log.used.eq(1)].copy()
    sel = all_sent[all_sent.lag==180]
    overlap = pd.read_csv(results/"overlap.csv")
    for r in overlap.itertuples():
        k = sel[(sel.window==r.window)&(sel.method=="K")].set_index("t").direction
        c = sel[(sel.window==r.window)&(sel.method==r.other)].set_index("t").direction
        same = k.index.intersection(c.index)
        agree = np.count_nonzero(k.loc[same]==c.loc[same])
        linked = np.sum(np.min(np.abs(np.subtract.outer(k.index.values,c.index.values)),axis=1)<=1800000)
        if (r.n_k,r.n_other,r.same_t,r.agree,r.within_30m,r.k_only)!=(len(k),len(c),len(same),agree,linked,len(k)-linked):
            raise ValueError("overlap")
    report["overlap_rows"] = len(overlap)
    keys = ["window","method","lag","t"]
    ref = all_sent.set_index(keys).sort_index()
    for variant,tab in [("aggressive","side_price"),("wait","waiting")]:
        alt = pd.read_csv(results/(variant+".csv.gz")).set_index(keys).sort_index()
        expected = pd.read_csv(results/(tab+".csv")).set_index(["window","method","lag","group"])
        grouped = alt.groupby(level=[0,1,2])
        cases = 0
        for key,y in grouped:
            x = ref.loc[y.index]
            groups = {"all":np.ones(len(x),bool),"long":x.direction==1,"short":x.direction==-1}
            if variant=="wait":
                wait = ((4-x.index.get_level_values("t")//60000)%5)*60
                np.testing.assert_array_equal(wait,x.wait_s)
                groups["off_grid"] = wait!=0
                groups.update({"wait_"+str(n):wait==n for n in (0,60,120,180,240)})
                np.testing.assert_array_equal(y.end_ms,x.end_ms)
            for name,take in groups.items():
                u,v = x.loc[take],y.loc[take]
                paired = u.priced & v.priced
                row = expected.loc[(*key,name),:]
                coins = dict(n=len(u),both_priced=paired.sum(),original=u.right.sum(),
                             alternate=v.right.sum(),lost=(u.right&~v.right).sum(),
                             gained=(~u.right&v.right).sum(),missing=v.missing.sum(),
                             positive=v.positive.sum(),stress_positive=v.stress_positive.sum(),
                             funding_changed=u.funded.ne(v.funded).sum())
                for col,amount in coins.items():
                    if row[col]!=amount:
                        raise RuntimeError((key,name,col))
                u,v = u[paired],v[paired]
                m,n = u.net_bp.mean(),v.net_bp.mean()
                lag = (v.entry_ms-u.entry_ms).median()
                np.testing.assert_allclose([row.net_bp,row.alternate_bp,row.net_delta_bp,row.lag_ms],
                                           [m,n,n-m,lag],rtol=0,atol=1e-9)
                cases += 1
        if cases!=len(expected):
            raise RuntimeError(tab)
        report[tab+"_rows"] = cases
    with dest.open("x") as f:
        json.dump(report,f,sort_keys=True,indent=2)
        f.write("\n")
    print(report)


if __name__=="__main__":
    validate(*map(Path,sys.argv[1:]))
