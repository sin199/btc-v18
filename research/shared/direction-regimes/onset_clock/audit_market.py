"""Independent audit from UTC minute membership and the two decoders' pinned second arrays.

No imports from the path builder, kline reader or pricing code. Each day is rebuilt as a
dictionary of requested minutes. Cross-midnight paths use the same UTC minute keys.
"""
from collections import defaultdict
from datetime import date,timedelta
from hashlib import sha256
from pathlib import Path
import json
import sys
import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
MS = 60_000
BASE = 1_638_316_800_000
DAILY = 1440*MS
OFFICIAL = "https://data.binance.vision/data/futures/um/daily/trades/BTCUSDT/"


def ensure(ok,info):
    if not ok:
        raise RuntimeError(info)


def times():
    issued = pd.read_csv(HERE/"locked/selected.csv")
    ranks = pd.read_csv(HERE/"locked/states.csv.gz",usecols=["reason","t"])
    return sorted(set(issued.t)|set(ranks[ranks.reason=="cooldown"].t))


def lookup_table(timestamps):
    want = defaultdict(set)
    for t in timestamps:
        ensure(t%MS==0,t)
        for n in range(37):
            when = t+n*MS
            day = (date(1970,1,1)+timedelta(days=when//DAILY)).isoformat()
            want[day].add(when)
    return want


def aggregate(chunk):
    hits = np.where(chunk[:,7]>0)[0]
    if len(hits)==0:
        return np.zeros(7,dtype=np.int64)
    y = chunk[hits]
    return np.array([y[0,1],max(y[:,2]),min(y[:,3]),y[-1,4],sum(y[:,5]+y[:,6]),
                     sum(y[:,5]),sum(y[:,7])],dtype=np.int64)


def inspect(timestamps,proofs,cache,manifest,book,market):
    desired = lookup_table(timestamps)
    declared = pd.read_csv(HERE/"days.csv").set_index("date")
    data = pd.read_csv(manifest).set_index("date")
    ensure(set(desired)==set(declared.index)==set(data.index) and len(data)==len(desired),"daily keys")
    minutes, discrepancies, totals = {},[],{}
    for day in sorted(desired):
        dates = sorted(desired[day])
        first = dates[0]//DAILY*DAILY
        name = "BTCUSDT-trades-"+day+".zip"
        h,file = (proofs/(day+".CHECKSUM")).read_text().split()
        ensure(h==declared.at[day,"sha256"] and file.lstrip("*")==name and
               declared.at[day,"url"]==OFFICIAL+name,day)
        with np.load(cache/(day+".npz"),allow_pickle=False) as bundle:
            raw,meta = bundle["x"],json.loads(str(bundle["info"]))
        stored = data.loc[day].to_dict()
        ensure(meta==dict(date=day,**stored) and meta["sha256"]==h and not meta["backwards"],day)
        ensure(sha256(raw.tobytes()).hexdigest()==meta["decimal_sha"]==meta["seconds_sha"],day)
        ensure(raw.shape==(60*len(dates),14) and meta["seconds"]==declared.at[day,"seconds"]==len(raw)
               and raw[:,7].sum()==meta["selected"],day)
        si = np.repeat(np.array(dates)//1000,60)+np.tile(np.arange(60),len(dates))
        for col in (0,9,11):
            ok = raw[:,col]>0
            ensure(np.array_equal(ok,raw[:,col+1]>0) and np.array_equal(si[ok],raw[ok,col]//1000),day)
        ensure(np.array_equal(raw[:,0]>0,raw[:,7]>0) and np.all(raw[:,7]>=raw[:,8]),"count")
        ix = (first-BASE)//MS
        n = int(book[ix:ix+1440,6].sum())
        totals[first] = (meta["records"],n,meta["records"]-n)
        for stamp,arr in zip(dates,raw.reshape(-1,60,14),strict=True):
            index = (stamp-BASE)//MS
            observed = aggregate(arr)
            if not np.array_equal(observed,book[index]):
                discrepancies.append([stamp,*observed,*book[index]])
            minutes[stamp] = arr
    actual = pd.read_csv(market/"totals.csv").values
    np.testing.assert_array_equal(actual,[[day,*rec] for day,rec in totals.items()])
    issues = pd.read_csv(market/"mismatches.csv")
    np.testing.assert_array_equal(issues.values,np.asarray(discrepancies,dtype=int).reshape(-1,15))
    return minutes,set(issues["at"]),{k for k,(_,_,diff) in totals.items() if diff!=0}


def seen(path,k,col):
    for j in range(k,k+10):
        if path[j,col]:
            return path[j,col+1],path[j,col],int(any(path[k:j+1,13]))
    return 0,0,int(any(path[k:k+10,13]))


def breach(a,px):
    if px<=0:
        return -1,0
    # 20 bp inclusive. Distance is in cents; round the barrier away from the reference.
    needed = (int(px)+499)//500
    up = np.where((a[:,7]>0)&(a[:,2]-px>=needed))[0]
    down = np.where((a[:,7]>0)&(px-a[:,3]>=needed))[0]
    x = up[0] if len(up) else len(a)
    y = down[0] if len(down) else len(a)
    return (-1,0) if x==y==len(a) else (min(x,y),int(x<y)-int(y<x))


def validate(cache,proofs,book_file,tape,market,dest):
    pins = json.loads((HERE/"months.json").read_text())
    ensure(sha256(book_file.read_bytes()).hexdigest()==pins["hashes"]["perp.npy"],"minute revision")
    book = np.load(book_file,mmap_mode="r",allow_pickle=False)
    t = times()
    minutes,issues,bad_days = inspect(t,proofs,cache,tape,book,market)
    flags = pd.read_csv(market/"quality.csv.gz").set_index("t")
    quotes = pd.read_csv(market/"quotes.csv.gz")
    ensure(len(quotes)==5*len(t) and flags.index.tolist()==t and
           sorted(quotes.t.unique())==t,"receipt and time counts")
    cross_midnight = quoted = touches = checked = 0
    for key,g in quotes.groupby("t"):
        ensure(g.lag.tolist()==[180,210,270,360,390],key)
        ids = [key+i*MS for i in range(37)]
        prior = book[(key-BASE)//MS-1,3]
        x = np.concatenate([minutes[k] for k in ids])
        dates = [k//DAILY*DAILY for k in ids]
        cross_midnight += int(dates[0]!=dates[-1])
        missing = False
        for row in g.itertuples():
            lag = row.lag
            for stem,when in [("entry",lag),("end",lag+1800)]:
                for suf,col in [("",0),("_buy",9),("_sell",11)]:
                    name = stem+suf
                    exp = tuple(getattr(row,name+z) for z in ("","_ms","_gap"))
                    ensure(seen(x,when,col)==exp,(key,lag,name))
                    quoted += 1
            missing |= not (row.entry and row.end)
            previous = breach(x[:lag],prior)[0]
            crossing = breach(x[lag:lag+1800],row.entry)
            ensure((previous,*crossing)==(row.pre_sec,row.hit_sec,row.first_side),(key,lag,"touch"))
            touches += 2
            ensure(int(np.any(x[:lag+1800,13]))==row.gap_path,(key,lag,"jump"))
            if lag in (180,360):
                dt = (4-(key//MS)%5)*60
                ensure(dt==row.wait_s and seen(x,lag+dt,0)==(row.wait_entry,row.wait_entry_ms,row.wait_gap),
                       (key,"late entry"))
                quoted += 1
            else:
                ensure((row.wait_s,row.wait_entry,row.wait_entry_ms,row.wait_gap)==(-1,)*4,"unused wait")
            checked += 1
        bad = len(set(ids)&issues)
        flag = bool(bad or missing or set(dates)&bad_days)
        r = flags.loc[key]
        ensure((prior,bad,int(key in issues),int(missing),int(flag),int(x[:,7].sum()),int(x[:,13].sum()))==
               (r.prior_close,r.mismatches,r.trigger_mismatch,r.missing,r.flag,r.observed,r.gaps),("flag",key))
        ensure(r.empty_minutes==sum(book[(i-BASE)//MS,4]==0 for i in ids),key)
        ensure(bool(r.day_difference)==(dates[0] in bad_days) and
               bool(r.last_day_difference)==(dates[-1] in bad_days),key)
    report = dict(unique_times=len(t),utc_crossings=cross_midnight,checked_quotes=quoted,
                  pre_and_post_checks=touches,receipt_pairs=checked,distinct_minutes=len(minutes),
                  whole_days=len(lookup_table(t)),days_with_count_difference=len(bad_days),
                  raw_vs_official_mismatch_minutes=len(issues),audit_errors=0)
    with dest.open("x") as f:
        json.dump(report,f,indent=2,sort_keys=True)
        f.write("\n")
    print(report)


if __name__=="__main__":
    validate(*map(Path,sys.argv[1:]))
