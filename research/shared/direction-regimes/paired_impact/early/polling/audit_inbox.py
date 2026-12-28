"""Check a scan by direct navigation of the UTC minute calendar. No shared scheduler."""
from collections import Counter
from pathlib import Path
from hashlib import sha256
import json
import sys
from ...independent import HOME, OLD, demand, read, same, output

D = HOME/"early"


def audit(source,schedule,report,minutes=None):
    checks = {}
    if minutes is not None:
        import numpy as np
        file = minutes/"perp.npy"
        demand(sha256(file.read_bytes()).hexdigest()==json.loads((OLD/"months.json").read_text())["hashes"]["perp.npy"],"archive")
        p = np.load(file,allow_pickle=False,mmap_mode="r")
    for r in read(source):
        t,h = int(r["t"]),int(r["elapsed"])
        a,b,c,n = map(int,(r["previous"],r["high"],r["low"],r["prints"]))
        if minutes is not None:
            i = (t-1638316800000)//60000
            demand((a,b,c,n)==(p[i-1,3],p[i+h-1,1],p[i+h-1,2],p[i+h-1,6]),"visible bar")
        demand((t,h) not in checks,"overlap")
        checks[t,h] = n>0 and max(b-a,a-c)>=(a+499)//500
    roster = {int(r["t"]) for r in read(D/"locked/roster.csv.gz")}
    demand(set(checks)=={(t,h) for t in roster for h in range(1,6)},"prefix coverage")
    got = Counter()
    for r in read(schedule):
        t,mode,k = int(r["t"]),r["scenario"],int(r["phase"])
        demand(t in roster and t%60000==0,"minute")
        got[t,mode,k] += 1
        if mode=="instant":
            age = 1
        else:
            age = next(i for i in range(1+(mode=="late"),7) if (t//60000+i)%5==k)
        count = age-int(mode=="late")
        for name,value in dict(batch=True,poll=t+age*60000,elapsed=count,lag=age*60+30,
                               latest=count==1,clean=not any(checks[t,h] for h in range(1,count+1))).items():
            same(name,r[name],value)
    expected = {("instant",-1)}|{(m,p) for m in ["ready","late"] for p in range(5)}
    demand(got==Counter((t,m,p) for m,p in expected for t in roster),"missing route")
    output(dict(scenarios=len(got),unique=len(roster),prefix_bars=len(checks),errors=0),report)


if __name__=="__main__":
    audit(*map(Path,sys.argv[1:]))
