"""Independent standard library ledger and observation audit. No scoring or fitting imports."""
from collections import Counter,defaultdict
import sys
from .independent import (HOME,OLD,DIRECT,AVERAGES,Totals,Funding,buckets,demand,month,output,
                          read,same,scored,verify_files)

NAMES = ("O","X","A","J","D","G","P","E","long","short","move15","fade15",
         "perp","fade_perp","spot","fade_spot")
MONTH = ("right","early","pre_move","flat","missing","priced","funded","positive",
         "stress_positive","net_bp","stress_bp","gap_path")
PAIR_BINS = ("n","longs","shorts","zero","both_right","both_early","fast_only","slow_only",
             "conflict","unresolved","same","flag")


def check_monthly(first):
    by = defaultdict(Counter)
    for (window,clock,name,t,lag),r in first.items():
        if lag!=180 or not r["issued"]:
            continue
        u = first[(window,clock,name,t,360)]
        k = by[(window,clock,name,month(t))]
        for v,h in [(r,"180"),(u,"360")]:
            for col in MONTH:
                k[col+"_"+h] += v[col] or 0
            k["long_ok_"+h] += v["right"] and v["d"]==1
            k["short_ok_"+h] += v["right"] and v["d"]==-1
        k.update({c:r[c] for c in ["n","longs","shorts","zero","flag"]})
        k["both_right"] += r["right"] and u["right"]
        k["both_early"] += r["early"] and u["early"]
        k["fast_only"] += r["right"] and not u["right"]
        k["slow_only"] += u["right"] and not r["right"]
        k["unresolved"] += not r["truth"] or not u["truth"]
        k["same"] += r["truth"]*u["truth"]==1
        k["conflict"] += r["truth"]*u["truth"]==-1
    seen = set()
    ids = ("window","clock","method","month")
    for row in read(DIRECT/"monthly.csv"):
        k = tuple(row[c] for c in ids)
        demand(k not in seen,k)
        for c in row.keys()-set(ids):
            same((k,c),row[c],by[k][c])
        seen.add(k)
    demand(set(by)==seen and len(seen)==24*4*16,"missing month")
    return len(seen)


def corrections(first,roster):
    ids = ("window","clock","method","lag","reference","ref_lag","group")
    n = 0
    for row in read(DIRECT/"corrections.csv"):
        window,clock,name,i,ref,j,group = [row[c] for c in ids]
        r = Counter()
        for t in roster[(window,clock)]:
            u,v = first[(window,clock,name,t,int(i))],first[(window,clock,ref,t,int(j))]
            if not u["issued"]:
                r["skipped"] += 1
                continue
            if group not in buckets(u["d"]):
                continue
            change = u["d"]!=v["d"]
            a,b = u["right"],v["right"]
            r["n"] += 1
            r["changed"] += change
            r["model_right"] += a
            r["ref_right"] += b
            r[["neither","loss","gain","both"][a*2+b]] += 1
            r["changed_neither"] += change and a+b==0
            r["sign_shift"] += u["truth"]!=v["truth"]
            r["net_right"] += a-b
            r["net_early"] += u["early"]-v["early"]
        r["rate_delta"] = r["net_right"]/r["n"]
        for c in row.keys()-set(ids):
            same((n,c),row[c],r[c])
        n += 1
    return n


def check_short(votes,flags,fund):
    p = {(int(row["t"]),int(row["sec"])):tuple(map(int,(row["ms"],row["price"],row["id_jump"])))
         for row in read(DIRECT/"probes.csv.gz")}
    vals,n = Totals(),0
    for (window,clock,t),v in votes.items():
        if clock!="K":
            continue
        for lag in [90,180,360]:
            a,x,i = p[t,lag]
            for h in [10,30,60,120,300,900,1800]:
                b,y,j = p[t,lag+h]
                for m in ["O","X","A","J","D","G"]:
                    sign = int(v[m])
                    if sign:
                        fx = fund.result(a,x,b,y,sign).copy()
                        fx.update(flag=flags[t],gap_path=int(i or j))
                        vals.add((window,clock,m,str(lag),str(h)),fx,sign)
                        n += 1
    groups = vals.validate(DIRECT/"horizons.csv",["window","clock","method","lag","horizon"])
    return dict(probe_pairs=n,probe_points=len(p),horizon_groups=groups)


def run(dest=None):
    for stem in ("STAGGER","RESULTS","LOCK"):
        verify_files(HOME,stem)
    verify_files(OLD,"REVIEW")
    votes = {(r["window"],r["clock"],int(r["t"])):r for r in read(HOME/"locked/votes.csv.gz")}
    flags = {int(r["t"]):int(r["flag"]) for r in read(OLD/"market/quality.csv.gz")}
    q = {(int(r["t"]),int(r["lag"])):{k:int(v) for k,v in r.items()}
         for r in read(OLD/"market/quotes.csv.gz")}
    first,roster = {},defaultdict(list)
    for window,clock,t in votes:
        roster[window,clock].append(t)
    fund,totals = Funding(),Totals()
    cnt = Counter()
    keys = ("window","clock","method","t","lag")
    for row in read(DIRECT/"ledger.csv.gz"):
        window,clock,name,stamp,lag = [row[k] for k in keys]
        t = int(stamp)
        raw = q[t,int(lag)]
        d = int(votes[window,clock,t][name])
        issued = int(name!="G" or d!=0)
        key = (window,clock,name,t,int(lag))
        demand(key not in first and name in NAMES,"duplicate")
        original = scored(raw,d,"first",flags[t],fund)
        original.update(d=d,issued=issued)
        for k in row.keys()-set(keys):
            same((key,k),row[k],original[k])
        first[key] = original
        cnt["ledger"] += 1
        if issued:
            totals.add((window,clock,name,"first",lag),original,d)
            alternate = scored(raw,d,"aggressive",flags[t],fund)
            totals.add((window,clock,name,"aggressive",lag),alternate,d)
            cnt["issued"] += 1
            cnt["aggressive"] += 1
    demand(len(votes)==2098 and len(first)==len(votes)*len(NAMES)*5,"size")
    cnt["groups"] = totals.validate(DIRECT/"summary.csv",["window","clock","method","mode","lag"])
    cnt["months"] = check_monthly(first)
    cnt["paired_comparisons"] = corrections(first,roster)
    cnt.update(check_short(votes,flags,fund))
    cnt["mismatches"] = 0
    output(dict(cnt),dest)


if __name__=="__main__":
    run(*sys.argv[1:])
