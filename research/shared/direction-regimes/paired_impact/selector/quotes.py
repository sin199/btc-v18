"""Make new schedules explicit. Reuse the same price and barrier definitions on extra minutes."""
from pathlib import Path
import sys
import numpy as np
import pandas as pd
from market import utc
from premium.tape import read,seconds
from onset_clock.quotes import reconcile,price,WIDTH
from ..base import OLD,check,inputs,save,dump,LAGS,previous
from ..stagger.market import align
from .archives import ids,items


def paths(cache,manifest):
    t = np.array(ids(),np.int64)
    targets = t//1000
    buffer = np.empty((len(t),WIDTH,14),np.int64)
    filled = np.zeros(buffer.shape[:2],bool)
    records = []
    for item in items():
        x,meta = read(cache,item)
        records.append(meta)
        when = utc(item[0])//1000+seconds(item[3])
        i,j = targets.searchsorted([when[0]-WIDTH+1,when[-1]+1])
        uses = np.zeros(len(x),bool)
        for k in range(i,j):
            start = targets[k]
            a,b = when.searchsorted([start,start+WIDTH])
            pos = when[a:b]-start
            check(not filled[k,pos].any(),"overlapping sources")
            buffer[k,pos] = x[a:b]
            filled[k,pos] = True
            uses[a:b] = True
        check(uses.all(),"unrequested print interval")
    check(filled.all(),"missing UTC second")
    tape = pd.read_csv(manifest)
    pd.testing.assert_frame_equal(pd.DataFrame(records)[tape.columns],tape,check_exact=True)
    return t,buffer,tape


def run(cache,tape,folder,dest):
    book,_ = inputs(folder)
    previous("market/quotes.csv.gz")
    t,x,table = paths(cache,tape)
    info,days,local = reconcile(t,x,book,table)
    q = pd.concat([price(t,x,info.prior_close.to_numpy(),lag) for lag in LAGS])
    q = q.sort_values(["t","lag"],ignore_index=True)
    check(len(q)==len(t)*5 and not q.duplicated(["t","lag"]).any(),"quote count")
    absent = q.entry.eq(0)|q.end.eq(0)
    info["missing"] = info.t.isin(q.loc[absent,"t"]).astype(int)
    fields = ["day_difference","last_day_difference","mismatches","missing"]
    info["flag"] = (info[fields]!=0).any(axis=1).astype(int)
    prior = pd.read_csv(OLD/"market/quotes.csv.gz")
    overlap = prior[prior.t.isin(t)].sort_values(["t","lag"],ignore_index=True)
    pd.testing.assert_frame_equal(overlap,q[q.t.isin(overlap.t)].reset_index(drop=True),check_exact=True)
    report = dict(days=len(table),raw_trades=int(table.records.sum()),selected_trades=int(table.selected.sum()),
       bytes=int(table.bytes.sum()),jump_count=int(table.jumps.sum()),seconds=int(table.seconds.sum()),
       different_days=int(days.difference.ne(0).sum()),different_minutes=len(local),times=len(t),
       trigger_minutes=int(info.trigger_mismatch.sum()),flagged=int(info.flag.sum()),receipts=len(q),
       missing=int(absent.sum()),paths_with_jump=int(info.gaps.gt(0).sum()),overlap_quotes=len(overlap),
       missing_by_side={k:int(q[k].eq(0).sum()) for k in ("entry_buy","end_buy","entry_sell","end_sell")})
    dest.mkdir(parents=True,exist_ok=False)
    for name,data in [("quotes.csv.gz",q),("quality.csv.gz",info),("differences.csv",local),
                      ("totals.csv",days),("opens.csv",align(q,book))]:
        save(data,dest/name)
    dump(report,dest/"evidence.json")
    print(report)


if __name__=="__main__":
    run(*map(Path,sys.argv[1:]))
