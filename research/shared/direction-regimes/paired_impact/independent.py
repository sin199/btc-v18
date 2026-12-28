"""Small offline audit primitives using only the Python standard library."""
from bisect import bisect_right
from collections import Counter, defaultdict
import csv
from datetime import datetime,timezone
from decimal import Decimal
from functools import lru_cache
import gzip
from hashlib import sha256
from math import isclose
from pathlib import Path
import json

HOME = Path(__file__).resolve().parent
OLD = HOME.parent/"onset_clock"
DIRECT = HOME/"results"
AVERAGES = ("gross_bp","net_bp","stress_bp","funding_bp","boundary_net_bp")
FLAGS = {"right","early","pre_move","funded","priced","issued","positive","stress_positive"}


def demand(condition,info):
    if not condition:
        raise ValueError(info)


def verify_files(folder,name):
    for line in (folder/(name+".sha256")).read_text().splitlines():
        h,p = line.split()
        demand(sha256((folder/p).read_bytes()).hexdigest()==h,p)


def read(path):
    with (gzip.open(path,"rt") if path.suffix==".gz" else path.open()) as source:
        yield from csv.DictReader(source)


def output(data,path):
    if path is None:
        print(json.dumps(data,sort_keys=True))
    else:
        with Path(path).open("x") as stream:
            json.dump(data,stream,sort_keys=True,allow_nan=False,indent=2)
            stream.write("\n")


def month(t):
    return datetime.fromtimestamp(t//1000,timezone.utc).strftime("%Y-%m")


def same(field,stored,value):
    if value is None:
        ok = stored==""
    elif stored in ["True","False"]:
        ok = int(stored=="True")==int(value)
    elif isinstance(value,float):
        ok = isclose(float(stored),value,rel_tol=3e-12,abs_tol=1e-9)
    else:
        ok = int(stored)==int(value)
    demand(ok,(field,stored,value))


class Funding:
    def __init__(self):
        rows = list(read(OLD/"settlements.csv"))
        self.events = [int(r["event_ms"]) for r in rows]
        self.bounds = [int(r["boundary"]) for r in rows]
        self.amount = [Decimal(r["rate"])*Decimal(r["mark"])*100 for r in rows]
        self.times = set(self.events)
        demand(len(rows)==3288 and all(a<b for a,b in zip(self.events,self.events[1:])),"funding")

    @lru_cache(maxsize=90000)
    def result(self,a,x,b,y,d):
        r = dict(n=1,longs=int(d==1),shorts=int(d==-1),zero=int(d==0),
                 priced=int(bool(d and x and y)),missing=int(not (x and y)),
                 flat=int(bool(x and x==y)),right=int(bool(x and y and (y-x)*d>0)),
                 truth=0 if not (x and y) else (1 if y>x else -1 if y<x else 0),
                 funded=0,event_tied=0,time_changed=0,positive=0,stress_positive=0,
                 **dict.fromkeys(AVERAGES,None))
        if r["priced"]:
            demand(0<a<b and b-a<28800000,"timestamp")
            def crossed(seq):
                j = bisect_right(seq,a)
                return j if j<len(seq) and seq[j]<=b else -1
            j,k = crossed(self.events),crossed(self.bounds)
            cost = self.amount[j]*d if j!=-1 else 0
            alt = self.amount[k]*d if k!=-1 else 0
            gain = Decimal((y-x)*d)
            gross = gain*10000/x
            net = ((gain-cost)*10000-7*(x+y))/x
            stress = ((gain-cost)*10000-15*(x+y))/x
            hour = ((gain-alt)*10000-7*(x+y))/x
            r.update(funded=int(j!=-1),event_tied=int(a in self.times or b in self.times),
                     time_changed=int(j!=k),positive=int(net>0),stress_positive=int(stress>0),
                     gross_bp=float(gross),funding_bp=float(Decimal(cost)*10000/x),
                     net_bp=float(net),stress_bp=float(stress),boundary_net_bp=float(hour))
        return r


def scored(raw,d,mode,flag,fund):
    def pick(endpoint):
        side = d if endpoint=="entry" else -d
        if mode=="aggressive" and not side:
            return 0,0
        key = endpoint+("" if mode=="first" else "_buy" if side>0 else "_sell")
        return raw[key+"_ms"],raw[key]
    r = fund.result(*pick("entry"),*pick("end"),d).copy()
    r.update(flag=flag,gap_path=raw["gap_path"])
    if mode=="first":
        age,facing = raw["hit_sec"],raw["first_side"]
        after = raw["pre_sec"]<0
        r.update(early=int(after and 300<=age<=1799 and d==facing and r["right"]),
                 pre_move=int(not after),fast=int(0<=age<=299),tie=int(age>=0 and facing==0),
                 no_touch=int(age==-1),first_correct=int(facing*d==1),first_opposite=int(facing*d==-1))
    return r


def buckets(d):
    return ("all","long") if d==1 else ("all","short") if d==-1 else ("all",)


class Totals:
    def __init__(self):
        self.by = defaultdict(Counter)

    def add(self,key,r,d):
        fields = {k:v for k,v in r.items() if v is not None}
        for group in buckets(d):
            self.by[key+(group,)].update(fields)

    def validate(self,file,columns):
        n = 0
        for row in read(file):
            k = tuple(row[c] for c in columns)+ (row["group"],)
            x = self.by.pop(k)
            for field in row.keys()-set(columns)-{"group"}:
                if field in AVERAGES:
                    want = x[field]/x["priced"] if x["priced"] else None
                elif field=="accuracy":
                    want = x["right"]/x["n"]
                else:
                    want = x[field] if field in x else None
                same((k,field),row[field],want)
            n += 1
        demand(not self.by,("missing sums",len(self.by)))
        return n
