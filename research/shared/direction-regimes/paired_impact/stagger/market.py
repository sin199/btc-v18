"""Five receipt clocks on the newly priced scheduled union. Prices are integer cents."""
import sys
from pathlib import Path
import numpy as np
import pandas as pd
from premium.tape import read,seconds
from onset_clock.quotes import reconcile,price,WIDTH
from ..base import check,inputs,save,dump,LAGS,START,M,OLD,previous
from .decode import items
from .tape import new_times


def paths(cache,manifest):
    t = new_times()
    indices = t//1000
    tape = np.zeros((len(t),WIDTH,14),dtype=np.int64)
    seen = np.zeros(tape.shape[:2],bool)
    records = []
    for item in items():
        a,meta = read(cache,item)
        records.append(meta)
        first = pd.Timestamp(item[0],tz="UTC").value//10**9
        sec = first+seconds(item[3])
        left = np.searchsorted(indices,sec[0]-WIDTH+1)
        right = np.searchsorted(indices,sec[-1],side="right")
        for k in range(left,right):
            u,v = sec.searchsorted([indices[k],indices[k]+WIDTH])
            loc = sec[u:v]-indices[k]
            check(not seen[k,loc].any(),"two sources for one second")
            tape[k,loc] = a[u:v]
            seen[k,loc] = True
    check(seen.all(),"a requested second was never decoded")
    tab = pd.read_csv(manifest)
    pd.testing.assert_frame_equal(pd.DataFrame(records)[tab.columns],tab,check_exact=True)
    return t,tape,tab


def align(q,book):
    result = []
    for k,g in q.groupby("lag"):
        i = ((g.t.to_numpy()-START)//M)
        for name,dt in (("entry",k),("end",1800+k)):
            if dt%60:
                continue
            ref = book[i+dt//60]
            act = ref[:,4]>0
            same = g[name].to_numpy()==ref[:,0]
            result.append(dict(lag=k,endpoint=name,n=len(g),missing_print=(g[name]==0).sum(),
                               no_trades=(~act).sum(),matched=(act&same).sum(),
                               different=(act&~same).sum()))
    return pd.DataFrame(result)


def run(cache,manifest,folder,dest):
    book,_ = inputs(folder)
    previous("market/quotes.csv.gz","market/quality.csv.gz")
    t,a,tab = paths(cache,manifest)
    info,days,bad = reconcile(t,a,book,tab)
    q = pd.concat([price(t,a,info.prior_close.to_numpy(),lag) for lag in LAGS])
    q = q.sort_values(["t","lag"],ignore_index=True)
    miss = (q.entry==0)|(q.end==0)
    info["missing"] = info.t.isin(q.loc[miss,"t"]).astype(int)
    info["flag"] = (info[["day_difference","last_day_difference","mismatches","missing"]]!=0).any(axis=1).astype(int)
    check(len(q)==len(t)*len(LAGS) and not q.duplicated(["t","lag"]).any(),"alignment")
    prior = pd.read_csv(OLD/"market/quotes.csv.gz")
    overlap = prior[prior.t.isin(t)].sort_values(["t","lag"],ignore_index=True)
    pd.testing.assert_frame_equal(overlap,q[q.t.isin(overlap.t)].reset_index(drop=True),check_exact=True)
    side_names = ["entry_buy","entry_sell","end_buy","end_sell"]
    report = dict(days=len(tab),archive_bytes=int(tab.bytes.sum()),raw_trades=int(tab.records.sum()),
        selected_trades=int(tab.selected.sum()),seconds=int(tab.seconds.sum()),times=len(t),
        receipt_pairs=len(q),missing=int(miss.sum()),flagged=int(info.flag.sum()),
        overlap_quotes=len(overlap),different_days=int(days.difference.ne(0).sum()),
        different_minutes=len(bad),trigger_minutes=int(info.trigger_mismatch.sum()),
        jumps=int(tab.jumps.sum()),paths_with_jump=int(info.gaps.gt(0).sum()),
        missing_by_side={k:int(q[k].eq(0).sum()) for k in side_names})
    dest.mkdir(exist_ok=False,parents=True)
    for file,df in [("quotes.csv.gz",q),("quality.csv.gz",info),("totals.csv",days),
                    ("differences.csv",bad),("opens.csv",align(q,book))]:
        save(df,dest/file)
    dump(report,dest/"evidence.json")
    print(report)


if __name__=="__main__":
    run(*map(Path,sys.argv[1:]))
