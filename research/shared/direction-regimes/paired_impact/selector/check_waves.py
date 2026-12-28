"""Alternative audit with integer minute lookup. No shared matching code or injected paths."""
from collections import Counter, defaultdict
from hashlib import sha256
from itertools import product
from pathlib import Path
import sys
from ..independent import HOME, read, same, demand, output

REL = "premium/market/waves.csv.gz"


def audit(folder, report):
    anchor = HOME.parent/REL
    demand(sha256(anchor.read_bytes()).hexdigest()=="1f07fcab75be048e239158d54891fa56e0f2a2e63af33b1d4c5ecd0d17c5178d","wave series")
    minute = 60000
    events = {}
    for r in read(anchor):
        t = int(r["touch"])
        if 1733011200000 <= t < 1796083200000:
            w = "primary" if t < 1780272000000 else "recent"
            demand(t % minute == 0 and t not in events and w==r["window"],"wave stamp")
            events[t] = (w,int(r["side"]))
    demand(Counter(x[0] for x in events.values())=={"primary":7835,"recent":2479},"denominator")
    schedules = defaultdict(dict)
    for r in read(HOME/"selector/locked/roster.csv"):
        when = int(r["t"])
        demand(when % minute == 0,"minute schedule")
        for a in "MF":
            if r["take_"+a]=="True":
                book = schedules[r["window"],r["clock"],a]
                demand(when not in book,"duplicate time")
                book[when] = (int(r["M"]),int(r["F"]))
    matches = {}
    for r in read(folder/"matched.csv.gz"):
        name = r["window"],r["clock"],int(r["lag"]),int(r["edge"]),int(r["touch"])
        demand(name not in matches,"duplicate match")
        matches[name] = r
    n = len(matches)
    stats = defaultdict(Counter)
    for t,(w,side) in events.items():
        demand(side in (-1,1),"direction")
        for c,k,e in product("KLR",(180,360),(0,59)):
            # 5 <= (touch + e - scheduled receipt) / 60 <= 30.
            # At +59s the integer-minute leads before adding e can only be 5..29.
            allowed = range(t-k*1000-30*minute+(minute if e else 0),t-k*1000-4*minute,minute)
            selected = {}
            for a in "MF":
                book = schedules[w,c,a]
                hit = [u for u in allowed if u in book]
                demand(len(hit)<=1,"overlap")
                if hit:
                    for b,d in zip("MF",book[hit[0]],strict=True):
                        selected[a+b] = (hit[0],d)
            if selected:
                r = matches.pop((w,c,k,e,t))
                demand(int(r["side"])==side,"wave side")
                for m in ("MM","MF","FM","FF"):
                    demand((int(r[m+"_t"]),int(r[m]))==selected.get(m,(-1,0)),"match")
            ref = selected.get("MM",(-1,0))[1]==side
            for m in ("MM","MF","FM","FF"):
                u,d = selected.get(m,(-1,0))
                ok = d==side
                for g in ("all","up" if side==1 else "down"):
                    z = stats[w,c,k,e,m,g]
                    z["total"] += 1
                    z["aligned"] += int(ok)
                    z["opposite"] += int(d==-side)
                    z["absent"] += int(u<0)
                    z["no_side"] += int(d==0 and u>=0)
                    z["found"] += int(ok and not ref)
                    z["lost"] += int(ref and not ok)
                    z["retained"] += int(ok and ref)
    demand(not matches and len(stats)==288,"complete grid")
    for r in read(folder/"counts.csv"):
        key = r["window"],r["clock"],int(r["lag"]),int(r["edge"]),r["method"],r["group"]
        z = stats.pop(key)
        z["missed"] = z["total"]-z["aligned"]
        z["recall"] = z["aligned"]/z["total"]
        for k,v in z.items():
            same((key,k),r[k],v)
    demand(not stats,"all counts")
    output(dict(matched_rows=n,cells=288,waves=len(events),audit_differences=0),report)


if __name__=="__main__":
    audit(*map(Path,sys.argv[1:]))
