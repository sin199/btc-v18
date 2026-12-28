"""Independently read the two closes from official ZIP members, then brute count prior ranks."""
import csv
from decimal import Decimal, ROUND_HALF_EVEN
from hashlib import sha256
from io import TextIOWrapper
from pathlib import Path
from zipfile import ZipFile
import json
import sys
import numpy as np
import pandas as pd
from onset_clock.audit_lock import START,CUTS,DAY,MIN,decisions
from ..independent import HOME,OLD,output,demand,verify_files,read,month
from ..stagger.audit_lock import reconstruct,conditions

S = HOME/"stagger"


def raw(source,minutes,archives,dest):
    """Use a separate trigger derivation plus the original decimals, including month boundaries."""
    hashes = json.loads((OLD/"months.json").read_text())["hashes"]
    def load(name):
        file = minutes/name
        demand(sha256(file.read_bytes()).hexdigest()==hashes[name],name)
        return np.load(file,mmap_mode="r",allow_pickle=False)
    points,gap = reconstruct(*conditions(load("perp.npy"),load("spot.npy")))
    expected = {}
    for c,indices in points.items():
        for i,n in zip(indices,gap[c],strict=True):
            t = START+int(i)*MIN
            if CUTS[0]-120*DAY<=t<CUTS[-1]:
                demand(t not in expected,"duplicate time")
                expected[t] = (c,int(n))
    wanted = {}
    for row in read(source):
        t = int(row["t"])
        demand(expected.pop(t)==(row["clock"],int(row["distance"])),"candidate")
        for tick,k in [(t,"now"),(t-15*MIN,"then")]:
            before = wanted.setdefault(tick,int(row[k]))
            demand(before==int(row[k]),"conflicting close")
    demand(not expected,"missing triggers")
    n = len(wanted)
    names = sorted(set(map(month,wanted)))
    pins = {r["month"]:r["sha256"] for r in read(HOME.parent/"sources.csv") if r["tag"]=="perp"}
    for label in names:
        fp = archives/("perp-"+label+".zip")
        demand(sha256(fp.read_bytes()).hexdigest()==pins[label],label)
        with ZipFile(fp) as z:
            name, = z.namelist()
            with z.open(name) as f:
                for r in csv.reader(TextIOWrapper(f,encoding="utf8")):
                    if not r[0].isdigit():
                        continue
                    t = int(r[0])
                    if t in wanted:
                        demand(int(r[6])==t+MIN-1 and Decimal(r[4])*100==wanted.pop(t),t)
    demand(not wanted,"closes")
    output(dict(archives=len(names),different_closes=n,candidates=sum(1 for _ in read(source)),
                mismatches=0),dest)


def audit(source,folder,dest):
    verify_files(HOME,"STAGGER")
    q = pd.read_csv(source)
    op = []
    for r in q.itertuples():
        x = Decimal(10**8)*(int(r.then)-int(r.now))/int(r.then)
        op.append(int(x.to_integral_value(rounding=ROUND_HALF_EVEN)))
    q["strength"] = op
    old = pd.read_csv(S/"locked/state.csv.gz").set_index("t")
    ranks = pd.read_csv(folder/"ranks.csv.gz").set_index("t")
    union = pd.read_csv(folder/"roster.csv").set_index("t")
    demand(ranks.index.equals(old.index) and union.index.is_unique,"ids")
    send,covered,stopped = set(),0,0
    for c in ("K","L","R"):
        last = 0
        for start,stop in zip(CUTS[:-1],CUTS[1:],strict=True):
            cap = CUTS[-2] if start<CUTS[-2] else CUTS[-1]
            sub = q[(q.clock==c)&(q.t>=start-120*DAY)&(q.t<stop)&(q.t+37*MIN<=cap)]
            t = sub.t.to_numpy()
            raw = sub.strength.to_numpy()
            n,g,code,last = decisions(t,raw,start,last)
            loc = t>=start
            rows = ranks.loc[t[loc]]
            for col,v in [("prior_F",n),("ge_F",g),("reason_F",code),("F",np.sign(raw)),("score_F",raw)]:
                demand(np.array_equal(rows[col],v[loc]),(col,c,start))
            demand((rows.block==start).all() and (rows.clock==c).all(),"metadata")
            send.update(t[(t>=CUTS[2])&(code=="send")].tolist())
            covered += int(loc.sum())
            stopped += int((code=="cooldown").sum())
    chosen = set(old.index[(old.index>=CUTS[2])&old.reason.eq("send")])
    demand(covered==len(ranks) and send|chosen==set(union.index),"union membership")
    for t,r in union.iterrows():
        m,f = old.loc[t],ranks.loc[t]
        v = "both" if t in send&chosen else ("only_F" if t in send else "only_M")
        demand(r.kind==v and r.take_F==(t in send) and r.take_M==(t in chosen) and
               (r.M,r.F,r.clock,r.window)==(m.direction,f.F,m.clock,m.window),t)
    output(dict(overlap=len(send&chosen),price=len(send),model=len(chosen),union=len(union),
                ranked=covered,held_back=stopped,mismatches=0),dest)


if __name__=="__main__":
    {"raw":raw,"ranks":audit}[sys.argv[1]](*map(Path,sys.argv[2:]))
