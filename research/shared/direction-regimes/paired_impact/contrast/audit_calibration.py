"""Independent tick-distance labels and sorted pairs with half credit for tied forecasts."""
from collections import defaultdict, Counter
from hashlib import sha256
from math import fsum
from pathlib import Path
import json
import sys

import numpy as np

from ..independent import OLD, HOME, read, output, demand, same
from ..early.audit_learn import target

ROOT = HOME/"contrast"
D = HOME/"early"


def check_labels(folder, labels, dest):
    fp = folder/"perp.npy"
    demand(sha256(fp.read_bytes()).hexdigest() == json.loads(
        (OLD/"months.json").read_text())["hashes"]["perp.npy"], "raw minute fingerprint")
    a = np.load(fp, mmap_mode="r", allow_pickle=False)
    rows = list(read(labels))
    ix = np.array([(int(r["t"])-1638316800000)//60000 for r in rows])
    live = np.array([bool((a[k:k+37,6]>0).all()) for k in ix])
    demand([r["valid"] for r in rows] == [str(x) for x in live], "missing bar convention")
    z = np.zeros((len(ix),2), int)
    z[live] = target(a, ix[live])[:,:2]
    demand(np.array_equal(z, [[int(r["fast"]),int(r["slow"])] for r in rows]),"minute labels")
    output(dict(checked=len(rows), available=int(live.sum()), errors=0),dest)


def pair_auc(y, values):
    counts = defaultdict(Counter)
    for s,v in zip(y,values,strict=True):
        counts[v][s] += 1
    prior = correct = 0
    for score, bucket in sorted(counts.items()):
        correct += bucket[1]*(2*prior+bucket[0])
        prior += bucket[0]
    total = 2*prior*(len(y)-prior)
    return correct/total if total else None


def check_values(labels, result, dest):
    fits = {r["block"]:r for r in read(D/"model/training.csv")}
    cases = defaultdict(list)
    missing = Counter()
    for a,b in zip(read(ROOT/"locked/ranks.csv.gz"),read(labels),strict=True):
        demand(a["t"]==b["t"] and b["valid"] in {"True","False"}, "identity")
        fold = fits[a["block"]]
        demand(int(fold["last"])+37*60000 <= int(fold["cutoff"]) < int(a["block"]) <= int(a["t"]),
               "training overlaps forecast")
        prior_up, prior_down = [int(fold[k])/int(fold["n"]) for k in ("up","down")]
        up,down = float(a["up"]),float(a["down"])
        outcome = int(b["fast"]) if b["fast"] == b["slow"] else 0
        for g in ("block","window"):
            key = g,a[g]
            if b["valid"] != "True":
                missing[key] += 1
                continue
            cases[key].append((outcome, up, down, prior_up, prior_down))
    seen = set()
    for r in read(result):
        grp = r["group"],r["segment"]
        target_name = r["target"]
        demand((grp,target_name) not in seen, "duplicate block")
        seen.add((grp,target_name))
        def value(u,d):
            return {"up":u, "down":d, "opportunity":u+d, "up_if_opportunity":u/(u+d)}[target_name]
        y,estimate,ref = [],[],[]
        for truth,u,d,v,w in cases[grp]:
            if target_name == "up_if_opportunity" and not truth:
                continue
            y.append(int(bool(truth) if target_name=="opportunity" else truth==(-1 if target_name=="down" else 1)))
            estimate.append(value(u,d))
            ref.append(value(v,w))
        n = len(y)
        def error(z):
            return fsum((pred-actual)**2 for pred,actual in zip(z,y,strict=True))/n
        expected = dict(candidates=len(cases[grp])+missing[grp], missing=missing[grp], n=n,
            positives=sum(y), observed=sum(y)/n, forecast=fsum(estimate)/n, baseline=fsum(ref)/n,
            brier=error(estimate), prior_brier=error(ref), improvement=error(ref)-error(estimate),
            auc=pair_auc(y,estimate), prior_auc=pair_auc(y,ref))
        for k,v in expected.items():
            same((grp,target_name,k), r[k], v)
    demand(len(seen)==32, "calibration table")
    output(dict(rows=len(seen), checked_aucs=2*len(seen), errors=0),dest)


if __name__=="__main__":
    {"raw":check_labels, "score":check_values}[sys.argv[1]](*map(Path,sys.argv[2:]))
