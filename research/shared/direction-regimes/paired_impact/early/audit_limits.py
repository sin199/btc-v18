"""Integer checks without pandas, NumPy, model code or an optimizer. No timestamps in outputs."""
from collections import Counter,defaultdict
from pathlib import Path
import sys
from ..independent import HOME, demand, read, output


def labels(market):
    truth = defaultdict(dict)
    for r in read(market/"quotes.csv.gz"):
        k,t = int(r["lag"]),int(r["t"])
        if k not in (180,360):
            continue
        a,b = int(r["entry"]),int(r["end"])
        end = ((b>a)-(a>b)) if a*b else 0
        side = int(r["first_side"]) if a else 0
        lead = side if int(r["pre_sec"])<0 and 300<=int(r["hit_sec"])<1800 else 0
        for name,value in (("terminal",end),("initial",side),("advance",lead)):
            demand(k not in truth[t,name],"duplicated truth")
            truth[t,name][k] = value
    cells = defaultdict(Counter)
    for r in read(HOME/"early/locked/roster.csv.gz"):
        t,w = int(r["t"]),r["window"]
        for m in "SOF":
            if r["take_"+m]!="True":
                continue
            for name in ("terminal","initial","advance"):
                q = truth[t,name]
                cells[w,m,name][int(r[m]),q[180],q[360]] += 1
    return cells


def minimum_good(n):
    return (7*n+9)//10


def max_kept(book,side=0):
    # Keep double hits first. Fill remaining slots with balanced numbers of single hits.
    base = Counter()
    for (d,x,y),amount in book.items():
        if side in (0,d):
            base[int(d==x),int(d==y)] += amount
    b = base[1,1]
    u,v = base[1,0],base[0,1]
    for k in range(sum(base.values()),0,-1):
        double = min(k,b)
        if minimum_good(k)<=double+min((k-double)//2,u,v):
            return k
    return 0


def bounds(book,floor,minimum):
    # Grant every flipped signal two wins, ignoring competition for the same timestamps.
    # If k signals of the final side need h wins at each delay, then they need at least
    # 2h-k doubles. The other two necessary conditions count wins per delay separately.
    total = sum(book.values())
    max_points = sum(n*max((d==x)+(d==y) for d in (-1,1)) for (_,x,y),n in book.items())
    per = []
    for side in (1,-1):
        own = [(x,y,n) for (d,x,y),n in book.items() if d==side]
        a,b,c,e = [sum(n for x,y,n in own if ok(x,y)) for ok in
                   (lambda x,y:True,lambda x,y:x==side,lambda x,y:y==side,lambda x,y:x==y==side)]
        avail = [(x,y,n) for (_,x,y),n in book.items()]
        f,g,h = [sum(n for x,y,n in avail if ok(x,y)) for ok in
                 (lambda x,y:x==side,lambda x,y:y==side,lambda x,y:x==y==side)]
        choices = {}
        for k in range(minimum,total-minimum+1):
            r = minimum_good(k)
            two = r*2-k
            if r>min(f,g) or two>h:
                continue
            lower = max(0,k-a,r-b,r-c,two-e)
            if lower<=min(k,total-a):
                choices[k] = lower
        per.append(choices)
    # Any successful repair must use one such count on each side.
    return min((nx+ny for x,nx in per[0].items() for y,ny in per[1].items()
                if floor<=x+y<=total and 2*(minimum_good(x)+minimum_good(y))<=max_points),default=None)


def validate(book,allocation,task,minimum,floor):
    demand(book.keys()==allocation.keys(),"witness coverage")
    issued = Counter()
    wins = Counter()
    changed = 0
    for slot,n in book.items():
        orig,x,y = slot
        p,q = allocation[slot]
        demand(p>=0 and q>=0 and p+q<=n,"single use")
        for d,num in [(1,p),(-1,q)]:
            changed += num*(d!=orig)
            issued[d] += num
            for i,label in enumerate((x,y)):
                wins[i,d] += num*(d==label)
    quantity = sum(issued.values())
    if task=="overall":
        demand(quantity>0 and min(wins[i,1]+wins[i,-1] for i in (0,1))>=minimum_good(quantity),"overall")
    else:
        for d in [1,-1]:
            demand(issued[d]>=minimum and min(wins[i,d] for i in (0,1))>=minimum_good(issued[d]),"sides")
    if task=="repair":
        demand(quantity>=floor,"rate")
        return changed
    demand(changed==0,"no switches")
    return quantity


def key(r):
    return r["window"],r["method"],r["target"]


def index(r):
    return tuple(int(r[k]) for k in ("d","fast","slow"))


def audit(market,result,out):
    supply = labels(market)
    observed = defaultdict(Counter)
    for r in read(result/"counts.csv"):
        demand(index(r) not in observed[key(r)],"distinct counts")
        observed[key(r)][index(r)] = int(r["n"])
    demand(supply==observed and len(supply)==18,"inputs")
    evidence = defaultdict(dict)
    for r in read(result/"witness.csv"):
        cell = evidence[key(r),r["task"]]
        demand(index(r) not in cell and int(r["n"])==supply[key(r)][index(r)],"counts")
        cell[index(r)] = int(r["long"]),int(r["short"])
    rows = []
    for r in read(result/"frontier.csv"):
        k = key(r)
        cases = supply.pop(k)
        n = sum(cases.values())
        months = {"primary":30,"recent":6}[k[0]]
        floor,side_min = 20*months,20*months//6
        demand((n,floor,side_min,months)==tuple(int(r[x]) for x in ("n","floor","side_min","months")),"volume")
        a,b = [max_kept(cases,d) for d in (1,-1)]
        lim = bounds(cases,floor,side_min)
        for task,estimate in (("overall",max_kept(cases) or None),
                              ("split",a+b if min(a,b)>=side_min else None),("repair",lim)):
            value = int(r[task]) if r[task] else None
            if value is not None:
                actual = validate(cases,evidence.pop((k,task)),task,side_min,floor)
                demand(actual==value,"witness value")
            if task=="repair":
                demand(estimate is None and value is None or estimate is not None and
                       (value is None or estimate<=value),"impossible bound")
            else:
                demand(value==estimate,"balanced pairs")
            rows.append(dict(window=k[0],method=k[1],target=k[2],task=task,
                             bound=estimate,witness=value,proved=value==estimate))
    demand(not supply and not evidence,"panels")
    output(dict(cases=len(rows),proved=sum(r["proved"] for r in rows),
                unresolved=[r for r in rows if not r["proved"]],checks=rows),out)


if __name__=="__main__":
    audit(*map(Path,sys.argv[1:]))
