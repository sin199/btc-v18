"""Scalar replay with complete past lists, separate from vector scoring and deque ranking."""
from collections import Counter,defaultdict
import csv
import gzip
import json
from math import exp,fsum
from pathlib import Path
import sys

from .base import HERE,check,dump,verify


def predicted(values,coef):
    clipped=[min(4,max(-4,(a-b)/c)) for a,b,c in zip(values,coef["mean"],coef["sd"],strict=True)]
    def logistic(weights):
        linear=fsum(w*v for w,v in zip(weights,[1]+clipped,strict=True))
        return 1/(1+exp(-linear))
    u,d=logistic(coef["up"]),logistic(coef["down"])
    return round((u+d)*10**8),round((u-d)*10**8)


def run(source,dest):
    verify("TIMING_DESIGN","LOCK")
    root=HERE/"locked"
    model=json.loads((root/"models.json").read_text())
    weights={item["start"]:item for item in model["parameters"]}
    history=defaultdict(list)
    counts=Counter()
    total=0
    previous=0
    with (root/"calls.csv").open() as a,gzip.open(root/"features.csv.gz","rt") as b,source.open() as c:
        for x,f,y in zip(csv.DictReader(a),csv.DictReader(b),csv.DictReader(c),strict=True):
            t=int(x["t"])
            side=int(x["old"])
            k=max(start for start in weights if start<=t)
            check(t-previous>=3_600_000 and f["t"]==x["t"]==y["t"] and
                  x["block"]==y["block"]==str(k) and x["old"]==y["old"] and
                  x["window"]==y["window"] and abs(side)==1,"clock")
            previous=t
            sent={"U":side,"O":side if int(x["X_sent"]) else 0}
            for name,tag in (("Z","X"),("ZB","B"),("ZD","D"),("F",None)):
                if tag:
                    names=model["fields"][:20]
                    if tag!="B":
                        names+=[("delay_" if tag=="D" else "index_")+field for field in ("dev60","d5","d15")]
                    valid=all(f[h]!="" for h in names)
                    v,g=predicted([float(f[h]) for h in names],weights[k]["B" if tag=="B" else "X"]) if valid else (0,0)
                    check(int(x[tag+"_score"])==g and int(x[tag+"_ok"])==valid,"old prediction")
                else:
                    valid=bool(f["span60"])
                    v=round(float(f["span60"])*10**8) if valid else 0
                sent[name]=0
                n=ge=0
                reason="tie" if valid else "missing"
                if v:
                    past=history[name,side][-120:]
                    n=len(past)
                    ge=n-len([a for a in past if a<v])
                    # Strictly exceed the upper middle historical observation when n is even.
                    allow=n<20 or v>sorted(past)[n//2]
                    reason="warm" if n<20 else "send" if allow else "rank"
                    if allow:
                        sent[name]=side
                    history[name,side].append(v)
                for field,value in (("score",v),("ge",ge),("prior",n),("reason",reason)):
                    check(y[name+"_"+field]==str(value),(t,name,field))
            for name,d in (("X_on_Z",x["X_raw"]),("fade60",x["fade60"]),("long",1),("short",-1)):
                sent[name]=int(d) if sent["Z"] else 0
            for name,d in sent.items():
                check(int(y[name+"_sent"])==d,(t,name,"decision"))
                counts[name]+=int(d!=0)
            total+=1
    check(total==1701,"calendar incomplete")
    report=dict(slots=total,ranks=4*total,scores=3*total,decisions=10*total,issued=counts,errors=0)
    dump(report,dest)
    print(report)


if __name__=="__main__":
    run(*map(Path,sys.argv[1:]))
