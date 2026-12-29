"""No third-party imports. Verify every directional count and optionally replay one public UTC day."""
import argparse
from array import array
from ast import literal_eval
from collections import Counter,defaultdict
from datetime import datetime,timezone
from io import BytesIO
import json
from pathlib import Path
import sys
from zipfile import ZipFile

from .recent import archive,cents,UM
from .review import HERE,files,require,rows

ROOT=HERE/"chronology-results"
ORIGIN=1701388800000
DAY=86_400_000
SIZE=1_578_240


def read_unsigned(z,name,kind,width):
    # Numeric one-dimensional NumPy format v1 only. No pickle, object arrays or executable headers.
    member=z.getinfo(name+".npy")
    require(member.file_size<=SIZE*width+1034,"unexpected member length")
    with z.open(member) as f:
        require(f.read(8)==b"\x93NUMPY\x01\x00","array version")
        n=int.from_bytes(f.read(2),"little")
        require(0<n<=1024,"array header")
        meta=literal_eval(f.read(n).decode("ascii"))
        require(meta==dict(descr="<u"+str(width),shape=(SIZE,),fortran_order=False),"field type")
        values=array(kind)
        require(values.itemsize==width,"integer width")
        values.frombytes(f.read())
        require(len(values)==SIZE,"full grid")
        if sys.byteorder=="big":
            values.byteswap()
        return values


def prices():
    with ZipFile(HERE/"rank-market/first.npz") as z:
        delay=read_unsigned(z,"delay","H",2)
        price=read_unsigned(z,"price","I",4)
    def first(t):
        i,rem=divmod(t-ORIGIN,60000)
        require(0<=i<SIZE and not rem,"aligned UTC minute")
        return (t+delay[i],price[i]) if delay[i]<10000 else (0,0)
    return first


def signed(first,t,lag,d):
    a=first(t+1000*lag)[1]
    b=first(t+1000*lag+1800000)[1]
    return int(a>0 and b>0 and (b-a)*d>0)


def directional(first):
    pending=defaultdict(list)
    sent={"P":0,"Q":0}
    plan=iter(rows(HERE/"chronology-lock/decisions.csv"))
    totals=defaultdict(Counter)
    volume=0
    n=0
    for r in rows(HERE/"rank-lock/decisions.csv.gz"):
        volume+=1
        t,d=int(r["t"]),int(r["side"])
        group=pending[r["block"],d,r["clocks"]]
        if r["passed"]=="1":
            group.append(t)
            tag,anchor="P",0
        else:
            anchor=next((s for s in reversed(group) if 3600000<=t-s<=604800000),0)
            if not anchor:
                continue
            group.remove(anchor)
            tag="Q"
        n+=1
        kept=t>=sent[tag]+3600000
        z=next(plan)
        require((int(z["t"]),z["arm"],int(z["side"]),int(z["anchor"]),int(z["kept"]))==
                (t,tag,d,anchor,int(kept)),"schedule")
        if not kept:
            continue
        sent[tag]=t
        for lag in (180,360):
            answer=signed(first,t,lag,d)
            for side in ("long" if d==1 else "short","all"):
                totals[r["window"],lag,side,tag].update(n=1,right=answer)
    require(volume==183019 and n==4396 and next(plan,None) is None,"schedule size")
    checked=[]
    for r in rows(ROOT/"contrasts.csv"):
        item=dict(window=r["window"],wait_min=int(r["lag"])//60-1,side=r["side"])
        for arm in ("p","q"):
            z=totals.pop((r["window"],int(r["lag"]),r["side"],arm.upper()))
            require(int(r[arm])==z["n"] and int(r[arm+"_right"])==z["right"],"direction")
            item[arm+"_right"]=z["right"]
            item[arm+"_n"]=z["n"]
        checked.append(item)
    require(not totals and len(checked)==12,"table")
    return dict(candidates=volume,decisions=n,comparisons=checked)


def example(first,local):
    # Pick by time alone: first P with both comparisons and all planned reads on the first UTC day.
    cases=[r for r in rows(HERE/"chronology-context/anchors.csv.gz") if r["complete"]=="1" and
           int(r["earlier"])>=ORIGIN and int(r["later"])+36*60000<ORIGIN+DAY]
    line=min(cases,key=lambda r:int(r["t"]))
    times=[int(line[k]) for k in ("earlier","t","later")]
    minutes=[x+j*60000 for x in times for j in [3,6,33,36]]
    day="2023-12-01"
    row=next(r for r in rows(HERE/"rank-lock/days.csv") if r["date"]==day)
    name="BTCUSDT-trades-"+day
    data=archive(row,UM+"daily/trades/BTCUSDT/"+name+".zip",local)
    with ZipFile(BytesIO(data)) as z:
        require(z.namelist()==[name+".csv"],"member")
        ids=iter(sorted(minutes))
        target=next(ids)
        previous=(0,0)
        with z.open(name+".csv") as f:
            for record in f:
                if record.startswith(b"id,"):
                    continue
                parts=record.split(b",")
                stamp=int(parts[-2])
                trade=int(parts[0])
                require(stamp>=previous[0] and trade>previous[1],"chronological rows")
                previous=(stamp,trade)
                if stamp>=target:
                    require(stamp<target+10000 and first(target)==(stamp,cents(parts[1].decode())),"first print")
                    target=next(ids,None)
                    if target is None:
                        break
        require(target is None,"missing print")
    result=[]
    for label,t in zip(("earlier","pass","later"),times,strict=True):
        decision=datetime.fromtimestamp((t+60000)//1000,timezone.utc).isoformat()
        result.append(dict(kind=label,decision_utc=decision,
                           first_cents=[first(t+m*60000)[1] for m in (3,6,33,36)],
                           right=[signed(first,t,k,int(line["side"])) for k in (180,360)]))
    return dict(day=day,side=int(line["side"]),sha256=row["sha256"],bytes=len(data),
                verified_prints=len(minutes),example=result)


def run():
    p=argparse.ArgumentParser()
    gp=p.add_mutually_exclusive_group()
    gp.add_argument("--public-day",action="store_true",help="download first UTC day plus official checksum")
    gp.add_argument("--zip",type=Path,help="already downloaded 2023-12-01 trade ZIP")
    p.add_argument("--json",type=Path,help="optional new output file")
    args=p.parse_args()
    for stage in ["PAIR_LOCK","PAIR_MARKET","CHRONOLOGY_LOCK","CHRONOLOGY_RESULTS","CHRONOLOGY_CONTEXT"]:
        files(HERE/(stage+".sha256"))
    first=prices()
    report=directional(first)
    for r in report["comparisons"]:
        print(r["window"],r["wait_min"],"min",r["side"],"P60",r["p_right"],"/",r["p_n"],
              "Q60",r["q_right"],"/",r["q_n"])
    if args.public_day or args.zip:
        report["public_day"]=example(first,args.zip)
        print("Verified",report["public_day"]["verified_prints"],"public first trades")
    if args.json:
        with args.json.open("x") as f:
            json.dump(report,f,indent=2,sort_keys=True)
            f.write("\n")
    print("PASS")


if __name__=="__main__":
    run()
