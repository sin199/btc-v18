"""Generate signed-independent quotes at every locked time, including suppressed proposals."""
from pathlib import Path
import sys
import numpy as np
import pandas as pd

from market import utc
from premium.tape import read, seconds
from spot.prints.quote import barrier, next_price
from .source import check, load, save, dump, ROOT, START, SPANS, M, DAY
from .tape import items, roster

LAGS = (180,210,270,360,390)
PRIMARY = (180,360)
WIDTH = 37*60
FIELDS = ["open","high","low","close","quantity","buy","trades"]


def windows(cache,tape):
    selected,blocked = roster()
    t = np.union1d(selected.t,blocked.t)
    check((t%M==0).all(), "UTC grid")
    x = np.empty((len(t),WIDTH,14),dtype=np.int64)
    filled = np.zeros((len(t),WIDTH),bool)
    recs = []
    for item in items():
        values,info = read(cache,item)
        recs.append(info)
        origin = utc(item[0])//1000
        times = seconds(item[3])+origin
        check(np.all(np.diff(times)>0),info["date"])
        uses = 0
        for j in np.flatnonzero((t//1000<=times[-1]) & (t//1000+WIDTH>times[0])):
            lo = t[j]//1000
            a,b = times.searchsorted([lo,lo+WIDTH])
            pos = times[a:b]-lo
            check(not filled[j,pos].any(), "duplicate second")
            filled[j,pos] = True
            x[j,pos] = values[a:b]
            uses += len(pos)
        check(uses>=len(times), "orphaned seconds")
    check(filled.all(),"incomplete requested interval")
    records = pd.DataFrame(recs)
    pd.testing.assert_frame_equal(records,pd.read_csv(tape))
    return t,x,records


def reconstruct(a):
    present = a[:,:,7]>0
    live = present.any(1)
    i = np.arange(len(a))
    first = present.argmax(1)
    last = 59-present[:,::-1].argmax(1)
    lower = np.where(present,a[:,:,3],np.iinfo(np.int64).max).min(1)
    return np.column_stack((a[i,first,1],a[:,:,2].max(1),np.where(live,lower,0),
                            a[i,last,4],a[:,:,5:7].sum((1,2)),a[:,:,5].sum(1),a[:,:,7].sum(1)))


def reconcile(t,x,book,days):
    # Whole-day row counts and local matching are distinct tests.
    by_date = {utc(r.date):int(r.records) for r in days.itertuples()}
    rows = []
    for b,observed in sorted(by_date.items()):
        ix = (b-START)//M
        expected = int(book[ix:ix+1440,6].sum())
        rows.append((b,observed,expected,observed-expected))
    day = pd.DataFrame(rows,columns=["utc","raw","minutes","difference"])
    d = day.set_index("utc").difference
    first = d.loc[t//DAY*DAY].to_numpy()
    last = d.loc[(t+37*M-1)//DAY*DAY].to_numpy()
    ids = ((t[:,None]-START)//M)+np.arange(37)
    minute,src,pos = np.unique(ids.ravel(),return_index=True,return_inverse=True)
    raw = x.reshape(-1,60,14)
    rebuilt = np.vstack([reconstruct(raw[ix]) for ix in np.array_split(src,32)])
    official = book[minute]
    bad = (rebuilt!=official).any(1)
    detail = pd.DataFrame(np.column_stack((START+minute[bad]*M,rebuilt[bad],official[bad])),
                          columns=["at"]+[side+"_"+c for side in ["raw","kline"] for c in FIELDS])
    local = bad[pos].reshape(len(t),37)
    table = pd.DataFrame(dict(t=t,prior_close=book[ids[:,0]-1,3],day_difference=first,
                              last_day_difference=last,mismatches=local.sum(1),
                              trigger_mismatch=local[:,0].astype(int),gaps=x[:,:,13].sum(1),
                              observed=x[:,:,7].sum(1),empty_minutes=(book[ids,4]==0).sum(1)))
    check(len(minute)*60==days.seconds.sum(), "unexpected window union")
    check(rebuilt[:,6].sum()==days.selected.sum(),"lost raw trades")
    return table,day,detail


def scheduled(x,t,d,column):
    # d may be a scalar or a vector of per-event delays, both in integer seconds.
    dist = np.broadcast_to(d,(len(t),))
    out = np.zeros((3,len(t)),dtype=np.int64)
    for sec in np.unique(dist):
        check(0<=sec and sec+10<=x.shape[1], "clock outside path")
        choose = np.flatnonzero(dist==sec)
        # Never gather duplicate copies of the full 37-minute paths for grouping.
        tmp = x[choose,sec:sec+10,:]
        out[:,choose] = next_price(tmp,0,column)
    ms,px,missing_id = out
    when = t+dist*1000
    check(np.array_equal(ms>0,px>0) and np.all((px==0)|((ms>=when)&(ms<when+10000))), "quote time")
    return ms,px,missing_id


def price(t,x,prev,lag):
    data = dict(t=t,lag=lag)
    for endpoint,where in [("entry",lag),("end",lag+1800)]:
        for suffix,column in [("",0),("_buy",9),("_sell",11)]:
            name = endpoint+suffix
            ms,px,jump = scheduled(x,t,where,column)
            data[name],data[name+"_ms"],data[name+"_gap"] = px,ms,jump
    data["pre_sec"],_ = barrier(x[:,:lag],prev)
    data["hit_sec"],data["first_side"] = barrier(x[:,lag:lag+1800],data["entry"])
    data["gap_path"] = (x[:,:lag+1800,13].sum(1)>0).astype(int)
    if lag in PRIMARY:
        wait = ((-(t+M))%(5*M))//1000
        data["wait_s"] = wait
        ms,px,jump = scheduled(x,t,lag+wait,0)
        data["wait_entry"],data["wait_entry_ms"],data["wait_gap"] = px,ms,jump
        aligned = wait==0
        check(np.all(ms[aligned]==data["entry_ms"][aligned]) and
              np.all(px[aligned]==data["entry"][aligned]),"unchanged phase")
    else:
        for name in ["wait_s","wait_entry","wait_entry_ms","wait_gap"]:
            data[name] = -1
    return pd.DataFrame(data)


def run(cache,folder,tape,dest):
    check(not dest.exists(),"new market output required")
    book = load(folder,"perp.npy")
    t,x,days = windows(cache,tape)
    quality,whole,local = reconcile(t,x,book,days)
    frames = [price(t,x,quality.prior_close.to_numpy(),d) for d in LAGS]
    q = pd.concat(frames).sort_values(["t","lag"],ignore_index=True)
    absent = q.entry.eq(0)|q.end.eq(0)
    quality["missing"] = quality.t.isin(q.loc[absent,"t"]).astype(int)
    quality["flag"] = ((quality.day_difference!=0)|(quality.last_day_difference!=0)|
                       (quality.mismatches>0)|(quality.missing>0)).astype(int)
    check(len(q)==len(t)*len(LAGS) and not q.duplicated(["t","lag"]).any(),"quote key")
    report = dict(days=len(days),new_archive_days=int(pd.read_csv(ROOT/"days.csv").previous.eq(0).sum()),
                  total_bytes=int(days.bytes.sum()),all_prints=int(days.records.sum()),
                  window_prints=int(days.selected.sum()),unique_seconds=int(days.seconds.sum()),
                  distinct_minutes=int(days.seconds.sum()//60),daily_count_differences=int(whole.difference.ne(0).sum()),
                  local_mismatches=len(local),trigger_mismatches=int(quality.trigger_mismatch.sum()),
                  id_gap_days=int(days.jumps.gt(0).sum()),id_gap_windows=int(quality.gaps.gt(0).sum()),
                  unique_times=len(t),flagged=int(quality.flag.sum()),quote_pairs=len(q),
                  absent=int(absent.sum()),aggressive_missing={key:int(q[key].eq(0).sum())
                  for key in ["entry_buy","entry_sell","end_buy","end_sell"]})
    dest.mkdir(parents=True)
    save(q,dest/"quotes.csv.gz")
    save(whole,dest/"totals.csv")
    save(local,dest/"mismatches.csv")
    save(quality,dest/"quality.csv.gz")
    dump(report,dest/"summary.json")
    print(report)


if __name__=="__main__":
    run(*map(Path,sys.argv[1:]))
