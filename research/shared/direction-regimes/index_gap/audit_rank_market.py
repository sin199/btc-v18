"""Re-expand every compressed minute and compare old reference prices. Optional raw candle audit."""
from datetime import date,timedelta
from hashlib import sha256
import json
from pathlib import Path
import sys
import numpy as np

from .base import M,HERE,OLD,check,dump,digest,previous,verify
from .audit_grade import rows

FIRST=1701388800000
ROOT=HERE/"rank-market"
N=1096*1440


def recover():
    with np.load(ROOT/"first.npz",allow_pickle=False) as src:
        check(set(src.files)=={"price","count","delay","suspect"},"fields")
        ms,px,n,w=[src[k].astype(np.int64) for k in ("delay","price","count","suspect")]
    check(all(z.shape==(N,) for z in (ms,px,n,w)),"minutes")
    check(np.all((ms>=0)&(ms<=60000)&(px>=0)&(n>=0)) and
          np.array_equal(ms==60000,px==0) and np.array_equal(n==0,px==0),"empty or bad bars")
    print_at=np.arange(FIRST,FIRST+N*60000,60000,dtype=np.int64)+ms
    print_at[n==0]=0
    return np.column_stack([print_at,px,n]).astype("<i8"),ms,w


def archives(tape):
    refs={r["date"]:r for r in rows(OLD/"tape.csv")}
    known={}
    for name in (OLD/"days.csv",HERE.parent/"ny_close/days.csv",HERE.parent/"premium/gaps/whole/days.csv"):
        for row in rows(name):
            check(known.setdefault(row["date"],row["sha256"])==row["sha256"],"earlier conflict")
    past=0
    total=0
    for i,(a,b) in enumerate(zip(rows(HERE/"rank-lock/days.csv"),rows(HERE/"rank-days.csv"),strict=True)):
        day=str(date(2023,12,1)+timedelta(days=i))
        check(day==a["date"]==b["date"] and a["sha256"]==b["sha256"],"hash key")
        check(int(a["previous"])==int(day in known) and known.get(day,b["sha256"])==b["sha256"],"earlier pin")
        sample=tape[1440*i:1440*(i+1)]
        check(sha256(sample.tobytes()).hexdigest()==b["verified"] and
              sample[:,2].sum()==int(b["records"]) and np.count_nonzero(sample[:,2])==int(b["minutes"]),
              "decode "+day)
        total+=int(b["bytes"])
        past+=int(a["previous"])
        if day in refs:
            old=refs.pop(day)
            check(all(old[k]==b[k] for k in ["bytes","records","sha256"]) and old["jumps"]==b["gaps"],
                  "archive comparison")
    check(i+1==1096 and not refs and past==1089,"incomplete registry")
    return total,past


def old_marks(tape):
    comparisons=0
    mismatch={(int(r["t"]),int(r["lag"])):r for r in rows(ROOT/"old-differences.csv")}
    for r in rows(OLD/"market/quotes.csv.gz"):
        lag=int(r["lag"])
        if lag not in (180,360):
            continue
        t=int(r["t"])
        diff=False
        for name,offset in (("entry",0),("end",30)):
            when=t+lag*1000+M*offset
            s,p,_=map(int,tape[(when-FIRST)//M])
            if s==0 or s>=when+10000:
                s=p=0
            if (s,p)!=(int(r[name+"_ms"]),int(r[name])):
                item=mismatch[t,lag]
                check((s,p)==(int(item[name+"_new_ms"]),int(item[name+"_new"])),"difference")
                diff=True
        if diff:
            del mismatch[t,lag]
        comparisons+=1
    check(not mismatch and comparisons==5862,"old prices")
    return comparisons


def compare_to_bars(tape,ms,flags,bars):
    # Reconstruct the candle counterpart from the compact exceptions for the offline check.
    opens=tape[:,1].copy()
    sizes=tape[:,2].copy()
    expected=np.zeros(N,dtype=int)
    for r in rows(ROOT/"exceptions.csv"):
        j,rem=divmod(int(r["minute_ms"])-FIRST,60000)
        check(rem==0 and 0<=j<N and expected[j]==0 and int(r["trade_open"])==opens[j]
              and int(r["trade_count"])==sizes[j],"exception key")
        opens[j],sizes[j]=int(r["candle_open"]),int(r["candle_count"])
        expected[j]=1
    if bars is not None:
        # There can be missing zero-volume candles with nonzero archival prices.
        ref=bars[-N:]
        use=(ref[:,6]>0)|(tape[:,2]>0)
        check(np.array_equal(ref[:,6],sizes) and np.array_equal(ref[use,0],opens[use]),"official K-lines")
    pdiff=(opens!=tape[:,1])&((sizes>0)|(tape[:,2]>0))
    cdiff=sizes!=tape[:,2]
    check(np.array_equal(flags,expected) and np.array_equal(flags,pdiff|cdiff),"price/count flags")
    bad_days=0
    for d,r in enumerate(rows(ROOT/"days.csv")):
        sl=slice(d*1440,(d+1)*1440)
        actual=[int(tape[sl,2].sum()),np.count_nonzero(tape[sl,2]),int(sizes[sl].sum()),
                int(cdiff[sl].sum()),int(pdiff[sl].sum()),np.count_nonzero(ms[sl]>=10000)]
        check(actual==[int(r[k]) for k in ["records","minutes","candle_trades","different_count",
                                            "different_price","unusable"]]
              and str(date(2023,12,1)+timedelta(days=d))==r["date"],"day quality")
        bad_days+=int(actual[0]!=actual[2])
    check(d+1==1096,"calendar")
    return int(pdiff.sum()),int(cdiff.sum()),bad_days


def references(bars):
    known={int(r["t"]):int(r["fade60"]) for r in rows(HERE/"locked/calls.csv")}
    checked=0
    for mark,r in zip(rows(ROOT/"baseline.csv.gz"),rows(HERE/"rank-lock/decisions.csv.gz"),strict=True):
        t=int(mark["t"])
        side=int(mark["fade60"])
        check(t==int(r["t"]) and side in (-1,0,1),"ordered directions")
        if bars is not None:
            i=len(bars)-N+(t-FIRST)//60000
            x,y=int(bars[i-60,3]),int(bars[i,3])
            check(min(x,y)>0 and side==int(x>y)-int(x<y),"fade60")
        if r["merged"]=="1":
            check(known.pop(t)==side,"old sign")
        checked+=1
    check(not known and checked==183019,"baseline size")
    return checked


def run(dest,folder=None):
    verify("PAIR_DAYS","PAIR_LOCK","PAIR_MARKET","LOCK")
    previous("tape.csv","market/quotes.csv.gz","months.json","days.csv")
    bars=None
    if folder is not None:
        raw=folder/"perp.npy"
        check(digest(raw)==json.loads((OLD/"months.json").read_text())["hashes"]["perp.npy"],"perpetual input")
        bars=np.load(raw,mmap_mode="r",allow_pickle=False)
    tape,ms,flags=recover()
    total,past=archives(tape)
    checked=old_marks(tape)
    prices,counts,days=compare_to_bars(tape,ms,flags,bars)
    n=references(bars)
    facts=dict(first_ms=FIRST,exclusive_end_ms=FIRST+N*M,minutes=N,archives=1096,bytes=total,
               trades=int(tape[:,2].sum()),empty=int(np.count_nonzero(ms==60000)),
               late=int(np.count_nonzero((ms>=10000)&(ms<60000))),different_price=prices,
               different_count=counts,flagged_minutes=int(flags.sum()),days_with_count_difference=days,
               checked_rg19=checked,disagree_rg19=sum(1 for _ in rows(ROOT/"old-differences.csv")),
               raw_hashes_checked=sum(1 for _ in rows(OLD/"tape.csv")),comparison_rows=n,
               matched_previous_directions=sum(1 for _ in rows(HERE/"locked/calls.csv")))
    check(facts==json.loads((ROOT/"facts.json").read_text()),"market totals")
    result=dict(recovered_daily_digests=1096,pinned_earlier=past,old_quote_pairs=checked,
                minutes=N,exceptions=int(flags.sum()),old_mismatches=facts["disagree_rg19"],
                raw_candles_checked=N if folder is not None else 0,
                raw_directions_checked=n if folder is not None else 0,errors=0)
    dump(result,dest)
    print(result)


if __name__=="__main__":
    run(*map(Path,sys.argv[1:]))
