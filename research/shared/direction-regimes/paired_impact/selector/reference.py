"""Independent month-package opens. A reference can be too late for the ten-second trading clock."""
from collections import Counter,defaultdict
from csv import reader,writer
from decimal import Decimal
from hashlib import sha256
from io import TextIOWrapper
from pathlib import Path
from zipfile import ZipFile
import sys
from ..independent import HOME,OLD,read,output,demand,month,verify_files

ROOT = HOME/"selector"


def extract(cache,dest):
    verify_files(ROOT,"CHOICES")
    times = [int(r["t"]) for r in read(ROOT/"locked/roster.csv")]
    wanted = {t+offset*60000 for t in times for offset in (3,6,33,36)}
    source = {r["month"]:r["sha256"] for r in read(HOME.parent/"sources.csv") if r["tag"]=="perp"}
    expected = {}
    for label in sorted(set(map(month,wanted))):
        file = cache/("perp-"+label+".zip")
        demand(sha256(file.read_bytes()).hexdigest()==source[label],label)
        with ZipFile(file) as archive:
            member, = archive.namelist()
            with archive.open(member) as stream:
                for values in reader(TextIOWrapper(stream,encoding="utf8")):
                    if not values[0].isdigit():
                        continue
                    t = int(values[0])
                    if t not in wanted:
                        continue
                    px = Decimal(values[1])*100
                    demand(px==int(px) and t not in expected and int(values[6])==t+59999,"minute grid")
                    expected[t] = int(px) if int(values[8])>0 and Decimal(values[5])>0 else 0
    demand(expected.keys()==wanted,"minute coverage")
    with dest.open("x",newline="") as f:
        out = writer(f,lineterminator="\n")
        out.writerow(["time","open_cents"])
        out.writerows(sorted(expected.items()))
    print(len(expected),"unique minute opens")


def run(source,dest):
    verify_files(ROOT,"CHOICES")
    opens = {int(r["time"]):int(r["open_cents"]) for r in read(source)}
    cells = defaultdict(Counter)
    for r in read(ROOT/"locked/roster.csv"):
        t = int(r["t"])
        for seconds in (180,360):
            x = opens[t+seconds*1000]
            y = opens[t+(seconds+1800)*1000]
            d = (1 if y>x else -1 if y<x else 0) if x and y else 0
            for a in "MF":
                if r["take_"+a]=="False":
                    continue
                for b in "MF":
                    side = int(r[b])
                    key = r["window"],r["clock"],a+b,seconds
                    cells[key].update(n=1,right=int(d==side!=0),flat=int(bool(x and y and x==y)),
                                      no_price=int(not(x and y)),longs=int(side==1),shorts=int(side==-1),
                                      long_ok=int(side==d==1),short_ok=int(side==d==-1))
    with dest.open("x",newline="") as f:
        out = writer(f,lineterminator="\n")
        attrs = list(next(iter(cells.values())))
        out.writerow(["window","clock","method","lag",*attrs])
        for k,v in sorted(cells.items()):
            out.writerow([*k,*(v[c] for c in attrs)])


def reconcile(source,extra,report):
    opens = {int(r["time"]):int(r["open_cents"]) for r in read(source)}
    refs = {int(r["t"]):r for r in read(ROOT/"locked/roster.csv")}
    observed = set()
    counts = Counter()
    different = []
    for i,folder in enumerate([OLD/"market",HOME/"stagger/market",extra]):
        for r in read(folder/"quotes.csv.gz"):
            t = int(r["t"])
            sec = int(r["lag"])
            if sec not in (180,360) or t not in refs:
                continue
            row = refs[t]
            src = 2 if row["kind"]=="only_F" else 0 if row["clock"]=="K" else 1
            if i!=src:
                continue
            demand((t,sec) not in observed,"duplicate price")
            observed.add((t,sec))
            for label,k in (("entry",0),("end",1800)):
                a = opens[t+(sec+k)*1000]
                b = int(r[label])
                counts["compared"] += 1
                counts["no_monthly_price"] += int(not a)
                counts["no_print_in_ten_seconds"] += int(not b)
                if a!=b:
                    different.append(dict(t=t,lag=sec,endpoint=label,open_cents=a,print_cents=b))
    demand(len(observed)==2*len(refs),"quotes")
    output(dict(**counts,unique_opens=len(opens),discrepancies=different),report)


if __name__=="__main__":
    {"extract":extract,"run":run,"reconcile":reconcile}[sys.argv[1]](*map(Path,sys.argv[2:]))
