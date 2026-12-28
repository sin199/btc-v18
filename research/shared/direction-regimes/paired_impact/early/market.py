"""Reconstruct untapped directions from raw calendars and join old observations by UTC time."""
from pathlib import Path
import sys
import numpy as np
import pandas as pd
from market import utc
from premium.tape import read, seconds
from onset_clock.quotes import WIDTH, price, reconcile
from ..base import OLD, LAGS, MAIN, START, M, inputs, previous, save, dump, check
from ..independent import verify_files
from ..stagger.market import align
from .archive import route, items
from .learn import SEL, ROOT

PAIR = ["t","lag"]


def reconstruct(cache, tape, t):
    starts = t//1000
    x = np.empty((len(t),WIDTH,14),dtype=np.int64)
    full = np.zeros((len(t),WIDTH),bool)
    records = []
    for job in items():
        raw,meta = read(cache,job)
        stamp = utc(job[0])//1000+seconds(job[3])
        records.append(meta)
        first,end = starts.searchsorted([stamp[0]-WIDTH+1,stamp[-1]+1])
        seen = np.zeros(len(raw),bool)
        for j in range(first,end):
            a,b = stamp.searchsorted([starts[j],starts[j]+WIDTH])
            ids = stamp[a:b]-starts[j]
            check(not full[j,ids].any(),"overlapping data")
            x[j,ids] = raw[a:b]
            full[j,ids] = True
            seen[a:b] = True
        check(seen.all(),"unrequested minute")
    check(full.all(),"incomplete path")
    days = pd.read_csv(tape)
    pd.testing.assert_frame_equal(pd.DataFrame(records)[days.columns],days,check_exact=True)
    known = pd.read_csv(SEL/"integrity/calendar/daily.csv").set_index("date")
    same = ["sha256","records","bytes","jumps"]
    pd.testing.assert_frame_equal(known.loc[days.date,same],days.set_index("date")[same],check_exact=True)
    return x,days


def combine(trace, extra, name):
    tables = []
    for code,folder in [("old",OLD/"market"),("selector",SEL/"prices"),("additional",None)]:
        t = trace.loc[trace.source==code,"t"]
        data = extra if folder is None else pd.read_csv(folder/(name+".csv.gz"))
        chunk = data[data.t.isin(t)]
        check(set(t)==set(chunk.t),("price source",code))
        tables.append(chunk)
    keys = PAIR if name=="quotes" else ["t"]
    out = pd.concat(tables,ignore_index=True).sort_values(keys,ignore_index=True)
    check(not out.duplicated(keys).any(),"duplicate")
    return out


def run(cache, tape, minutes, dest):
    verify_files(ROOT,"ROUTES")
    verify_files(SEL,"QUOTES")
    previous("market/quotes.csv.gz","market/quality.csv.gz")
    p,_ = inputs(minutes)
    trace = route()
    new = trace.loc[trace.source=="additional","t"].to_numpy()
    data, days = reconstruct(cache,tape,new)
    qual,counts,bad = reconcile(new,data,p,days)
    fresh = pd.concat([price(new,data,qual.prior_close.to_numpy(),k) for k in LAGS])
    absent = (fresh.entry==0)|(fresh.end==0)
    qual["missing"] = qual.t.isin(fresh.loc[absent,"t"]).astype(int)
    flags = ["day_difference","last_day_difference","mismatches","missing"]
    qual["flag"] = qual[flags].ne(0).any(axis=1).astype(int)
    allq = combine(trace,fresh,"quotes")
    visibility = combine(trace,qual,"quality")
    check(len(allq)==len(trace)*len(LAGS) and set(allq.lag)==set(LAGS),"complete")
    opens = align(allq,p)
    # Minute proxy used in training. Keep misses/ties and compare with trade-level labels.
    diagnostics = []
    for lag in MAIN:
        g = allq[allq.lag==lag]
        i = ((g.t.to_numpy()-START)//M)
        old = p[i-1,3]
        k = lag//60
        pre = i[:,None]+np.arange(k)
        past = ((p[pre,1].max(1)-old)*500>=old)|((old-p[pre,2].min(1))*500>=old)
        nxt = i[:,None]+k+np.arange(30)
        x = p[i+k,0,None]
        seen = p[nxt,6]>0
        up = seen & (p[nxt,1]*500>=x*501)
        down = seen & (p[nxt,2]*500<=x*499)
        a,b = [np.where(r.any(1),r.argmax(1),30) for r in [up,down]]
        h = np.minimum(a,b)
        active = p[i+k,6]>0
        minute = np.where(active & ~past & (h>=5),np.sign(b-a),0)
        tick = np.where((g.pre_sec<0)&(g.hit_sec>=300)&(g.hit_sec<1800),g.first_side,0)
        diagnostics.append(pd.DataFrame(dict(t=g.t.to_numpy(),lag=lag,
            before_min=past, before_trade=g.pre_sec.to_numpy()>=0,
            same_minute=(a==b)&(h<30),valid_kline=active,valid_trade=g.entry.to_numpy()>0,
            proxy=minute,trade=tick,changed=minute!=tick)))
    diff = pd.concat(diagnostics,ignore_index=True)
    report = dict(total_t=len(trace),new_t=len(new),extra_days=len(days),utc_day_crossings=int(
                  ((new//86400000)!=((new+37*M-1)//86400000)).sum()),archive_bytes=int(days.bytes.sum()),
                  new_reads=int(days.records.sum()),selected=int(days.selected.sum()),
                  requested_seconds=int(days.seconds.sum()),delta_minutes=len(bad),
                  trigger_mismatch=int(qual.trigger_mismatch.sum()),flagged=int(visibility.flag.sum()),
                  quote_pairs=len(allq),unpriced=int(((allq.entry==0)|(allq.end==0)).sum()),
                  main_proxy_changes=int(diff.changed.sum()),main_proxy_rows=len(diff))
    dest.mkdir(parents=True,exist_ok=False)
    for name,frame in [("quotes.csv.gz",allq),("quality.csv.gz",visibility),("opens.csv",opens),
                       ("discrepancies.csv",bad),("daytotals.csv",counts),("targets.csv.gz",diff)]:
        save(frame,dest/name)
    dump(report,dest/"evidence.json")
    print(report)


if __name__=="__main__":
    run(*map(Path,sys.argv[1:]))
