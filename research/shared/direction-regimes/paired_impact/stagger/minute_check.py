"""Separate official minute-open cross-check. Never substitute these bars for ten-second receipts."""
from pathlib import Path
import json
import sys
from hashlib import sha256
from collections import Counter
import csv
import numpy as np
from ..independent import HOME,OLD,demand,read,verify_files

SRC = HOME/"stagger"


def run(folder,out):
    verify_files(HOME,"STAGGER")
    pin = json.loads((OLD/"months.json").read_text())["hashes"]["perp.npy"]
    path = folder/"perp.npy"
    demand(sha256(path.read_bytes()).hexdigest()==pin,"minute digest")
    p = np.load(path,mmap_mode="r",allow_pickle=False)
    tally = {}
    for r in read(SRC/"locked/selected.csv"):
        t,d = int(r["t"]),int(r["direction"])
        idx = (t-1638316800000)//60000
        for m in (3,6):
            i,j = idx+m,idx+m+30
            usable = bool(p[i,4]>0 and p[j,4]>0)
            change = int(p[j,0])-int(p[i,0])
            side = (1 if change>0 else -1 if change<0 else 0) if usable else 0
            key = r["window"],r["clock"],60*m
            c = tally.setdefault(key,Counter())
            c.update(n=1,right=int(side*d==1),longs=int(d==1),shorts=int(d==-1),
                     long_ok=int(d==1==side),short_ok=int(d==-1==side),
                     zero_volume=int(not usable),flat=int(usable and change==0),
                     fade15_right=int(side*int(r["fade15"])==1))
    keys = list(next(iter(tally.values())))
    with out.open("x",newline="") as f:
        w = csv.writer(f,lineterminator="\n")
        w.writerow(["window","clock","lag",*keys])
        for key,counts in sorted(tally.items()):
            w.writerow([*key,*(counts[c] for c in keys)])


if __name__=="__main__":
    run(*map(Path,sys.argv[1:]))
