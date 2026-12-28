"""Independently key 37-minute paths by UTC day, check prices and barrier order."""
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
import sys
import numpy as np

from onset_clock.audit_market import aggregate, breach, seen
from ..audit_probes import chunks, decode
from ..independent import HOME, OLD, read, demand, verify_files, output

HERE = HOME/"early"
SEL = HOME/"selector"
MINUTE = 60_000
DAY = 1440*MINUTE
EPOCH = 1638316800000


def proxy(bar, k):
    # Row zero is the pre-trigger close. Bar one is T.
    anchor = int(bar[0,3])
    need = (anchor+499)//500
    before = any(max(r[1]-anchor,anchor-r[2])>=need for r in bar[1:1+k])
    px = int(bar[k+1,0])
    level = (px+499)//500
    direction,tie = 0,False
    for j,r in enumerate(bar[k+1:k+31]):
        if r[6]==0:
            continue
        up = int(r[1]-px>=level)
        down = int(px-r[2]>=level)
        if up or down:
            tie = bool(up and down)
            if not before and j>=5 and bar[k+1,6]>0:
                direction = up-down
            break
    return before,tie,direction


def old_roster():
    selected = {int(r["t"]) for r in read(OLD/"locked/selected.csv")}
    selected.update(int(r["t"]) for r in read(OLD/"locked/states.csv.gz") if r["reason"]=="cooldown")
    plus = {int(r["t"]) for r in read(SEL/"locked/roster.csv") if r["take_M"]=="False"}
    return selected,plus


def retrieve(cache, key, all_times, required, source, calendar, proofs):
    blocks = chunks(all_times)
    metadata = {r["date"]:r for r in read(source)}
    demand(metadata.keys()==blocks.keys(),key)
    selected = chunks(required)
    res = {}
    for day in selected:
        entry = metadata[day]
        check_value,filename = (proofs/(day+".CHECKSUM")).read_text().split()
        demand(check_value==entry["sha256"] and filename.lstrip("*")=="BTCUSDT-trades-"+day+".zip"
               and all(calendar[day][k]==entry[k] for k in ("sha256","records","bytes","jumps")),day)
        a = decode(day,blocks[day],cache,entry)
        want = set(selected[day])
        for s,minute in zip(blocks[day],a,strict=True):
            if s in want:
                res[1000*s] = minute
    demand(len(res)==sum(map(len,selected.values())), "minute count")
    return res


def audit(minutes, proofs, old, extra, cache, manifest, market, dest):
    verify_files(HERE,"LOCK")
    verify_files(HERE,"ROUTES")
    verify_files(SEL,"QUOTES")
    fp = minutes/"perp.npy"
    demand(sha256(fp.read_bytes()).hexdigest()==json.loads((OLD/"months.json").read_text())["hashes"]["perp.npy"],
           "perpetual OHLCV")
    p = np.load(fp,mmap_mode="r",allow_pickle=False)
    calendar = {r["date"]:r for r in read(SEL/"integrity/calendar/daily.csv")}
    gaps = {int((np.datetime64(d,"D")-np.datetime64("1970-01-01","D")).astype(int))*DAY:
            int(r["difference"]) for d,r in calendar.items()}
    a,b = old_roster()
    all_t = {int(r["t"]) for r in read(HERE/"locked/roster.csv.gz")}
    q = {(int(r["t"]),int(r["lag"])):{k:int(v) for k,v in r.items()}
         for r in read(market/"quotes.csv.gz")}
    flags = {int(r["t"]):{k:int(v) for k,v in r.items()} for r in read(market/"quality.csv.gz")}
    targets = {(int(r["t"]),int(r["lag"])):r for r in read(market/"targets.csv.gz")}
    errors = {int(r["at"]):tuple(int(v) for k,v in r.items() if k!="at")
              for r in read(market/"discrepancies.csv")}
    counts = Counter()
    fresh = all_t-a-b
    demand(len(fresh)==942 and len(q)==len(all_t)*5 and len(targets)==len(all_t)*2,"shape")
    for tag,roster,chosen,src,days in [("old",a,all_t&a,old,OLD/"tape.csv"),
               ("selector",b,(all_t-a)&b,extra,SEL/"tape.csv"),("additional",fresh,fresh,cache,manifest)]:
        paths = retrieve(src,tag,roster,chosen,days,calendar,proofs)
        bad = set()
        for when,part in paths.items():
            expected = p[(when-EPOCH)//MINUTE]
            got = aggregate(part)
            if np.any(got!=expected):
                bad.add(when)
                if tag=="additional":
                    demand(errors.pop(when)==(*got,*expected),when)
        counts[tag] = len(chosen)
        counts[tag+"_minutes"] = len(paths)
        counts[tag+"_different"] = len(bad)
        for t in sorted(chosen):
            times = [t+k*MINUTE for k in range(37)]
            series = np.vstack([paths[k] for k in times])
            i = (t-EPOCH)//MINUTE
            prior = int(p[i-1,3])
            absent = False
            for lag in (180,210,270,360,390):
                row = q.pop((t,lag))
                for name,offset in (("entry",lag),("end",lag+1800)):
                    for suffix,col in [("",0),("_buy",9),("_sell",11)]:
                        expected = seen(series,offset,col)
                        demand(expected==tuple(row[name+suffix+key] for key in ("","_ms","_gap")),
                               (t,lag,name,suffix))
                        counts["price_checks"] += 1
                        if col==0 and not expected[0]:
                            absent = True
                            counts["missing_prints"] += 1
                pre = breach(series[:lag],prior)[0]
                age,side = breach(series[lag:lag+1800],row["entry"])
                demand((pre,age,side)==(row["pre_sec"],row["hit_sec"],row["first_side"]), (t,lag))
                demand(int(series[:lag+1800,13].any())==row["gap_path"],"trade id checks")
                counts["path_pairs"] += 1
                if lag not in (180,360):
                    continue
                label = targets.pop((t,lag))
                before,tie,proxy_side = proxy(p[i-1:i+37],lag//60)
                tick_side = side if pre<0 and 300<=age<1800 else 0
                demand(int(label["proxy"])==proxy_side and int(label["trade"])==tick_side,"target")
                for k,v in dict(before_min=before,before_trade=pre>=0,same_minute=tie,
                   valid_kline=p[i+lag//60,6]>0,valid_trade=row["entry"]>0,
                   changed=proxy_side!=tick_side).items():
                    demand(str(bool(v))==label[k],(k,v,t))
                counts["target_checks"] += 1
                counts["target_changed"] += int(proxy_side!=tick_side)
            start,last = gaps[t//DAY*DAY],gaps[times[-1]//DAY*DAY]
            n = len(bad.intersection(times))
            actual = dict(t=t,prior_close=prior,day_difference=start,last_day_difference=last,
                          mismatches=n,trigger_mismatch=int(t in bad),gaps=series[:,13].sum(),
                          observed=series[:,7].sum(),empty_minutes=int((p[i:i+37,6]==0).sum()),
                          missing=int(absent),flag=int(bool(n or start or last or absent)))
            demand(actual==flags.pop(t),("quality flags",t))
        del paths
    demand(not errors and not q and not targets and not flags, "unexamined records")
    output(dict(**counts,anchors=len(all_t),audit_errors=0),dest)


if __name__=="__main__":
    audit(*map(Path,sys.argv[1:]))
