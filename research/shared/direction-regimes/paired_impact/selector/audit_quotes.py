"""A separate lookup from day/bucket records, including minute edges and five receipt pairs."""
from pathlib import Path
from hashlib import sha256
import json
import sys
import numpy as np
from onset_clock.audit_market import aggregate,seen,breach
from ..audit_probes import chunks,decode
from ..independent import HOME,OLD,output,read,demand,verify_files

S = HOME/"selector"
MIN = 60000
DAY = MIN*1440
BASE = 1638316800000


def check(minutes,cache,proofs,manifest,market,target):
    verify_files(S,"CHOICES")
    verify_files(S,"DAYS")
    fp = minutes/"perp.npy"
    demand(sha256(fp.read_bytes()).hexdigest()==json.loads((OLD/"months.json").read_text())["hashes"]["perp.npy"],
           "perpetual minute source")
    p = np.load(fp,mmap_mode="r",allow_pickle=False)
    when = sorted(int(z["t"]) for z in read(S/"locked/roster.csv") if z["take_M"]=="False")
    raw = {r["date"]:r for r in read(manifest)}
    pinned = {r["date"]:r for r in read(S/"days.csv")}
    clock = chunks(when)
    demand(len(when)==1266 and pinned.keys()==clock.keys()==raw.keys(),"source days")
    day_gap,rows,error = {},{},{}
    for day,requests in clock.items():
        entry = pinned[day]
        h,filename = (proofs/(day+".CHECKSUM")).read_text().split()
        demand(h==entry["sha256"]==raw[day]["sha256"] and
               filename.lstrip("*")=="BTCUSDT-trades-"+day+".zip",day)
        x = decode(day,requests,cache,raw[day])
        start = requests[0]//86400*DAY
        i = (start-BASE)//MIN
        a,b = int(raw[day]["records"]),int(p[i:i+1440,6].sum())
        day_gap[start] = (a,b,a-b)
        for tick,path in zip(requests,x,strict=True):
            t = tick*1000
            demand(t not in rows,"duplicate minute")
            rows[t] = path
            m = p[(t-BASE)//MIN]
            z = aggregate(path)
            if not np.array_equal(m,z):
                error[t] = (*z,*m)
    totals = {int(r["utc"]):tuple(int(r[k]) for k in ["raw","minutes","difference"])
              for r in read(market/"totals.csv")}
    bad = {int(r["at"]):tuple(int(v) for k,v in r.items() if k!="at")
           for r in read(market/"differences.csv")}
    demand(totals==day_gap and bad==error,"source consistency")
    prices = {(int(r["t"]),int(r["lag"])):{k:int(v) for k,v in r.items()} for r in read(market/"quotes.csv.gz")}
    flags = {int(r["t"]):{k:int(v) for k,v in r.items()} for r in read(market/"quality.csv.gz")}
    marks = paths = cross = missing = flagged = 0
    for t in when:
        keys = [t+j*MIN for j in range(37)]
        full = np.concatenate([rows[m] for m in keys])
        base = p[(t-BASE)//MIN-1,3]
        absent = False
        for lag in (180,210,270,360,390):
            r = prices.pop((t,lag))
            for key,sec in [("entry",lag),("end",lag+1800)]:
                for suffix,col in [("",0),("_buy",9),("_sell",11)]:
                    z = seen(full,sec,col)
                    demand(z==tuple(r[key+suffix+name] for name in ("","_ms","_gap")),(t,key,sec))
                    marks += 1
                    if not col:
                        flagged += int(bool(z[2]))
                        missing += int(not z[0])
                        absent |= not z[0]
            pre = breach(full[:lag],base)[0]
            hit,side = breach(full[lag:lag+1800],r["entry"])
            demand((pre,hit,side)==(r["pre_sec"],r["hit_sec"],r["first_side"]),"first movement")
            demand(int(full[:lag+1800,13].any())==r["gap_path"],"path id jump")
            if lag in (180,360):
                wait = (4-t//MIN%5)*60
                demand(r["wait_s"]==wait and seen(full,lag+wait,0)==
                       (r["wait_entry"],r["wait_entry_ms"],r["wait_gap"]),"boundary")
            paths += 2
        a,b = [m//DAY*DAY for m in (keys[0],keys[-1])]
        cross += a!=b
        u,v = day_gap[a][-1],day_gap[b][-1]
        n = sum(k in error for k in keys)
        want = dict(t=t,prior_close=base,day_difference=u,last_day_difference=v,
                    mismatches=n,trigger_mismatch=int(t in error),gaps=full[:,13].sum(),
                    observed=full[:,7].sum(),empty_minutes=sum(p[(m-BASE)//MIN,4]==0 for m in keys),
                    missing=int(absent),flag=int(bool(n or u or v or absent)))
        demand(want==flags.pop(t),("quality",t))
    demand(not prices and not flags,"extra observations")
    output(dict(times=len(when),checked_minutes=len(rows),days=len(raw),cross_midnight=cross,
                references=marks,main_print_jump_flags=flagged,no_price=missing,barriers=paths,
                source_minute_discrepancies=len(error),audit_mismatches=0),target)


if __name__=="__main__":
    check(*map(Path,sys.argv[1:]))
