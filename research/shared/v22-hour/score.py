"""Score only after committing the unsigned availability and signed decision ledger."""
import csv
import gzip
import json
from pathlib import Path
import sys

import numpy as np

from collect import DAY, F, M, WINDOWS
from market import digest, read, reconcile, write_json, write_table

SEED = dict(E=22071, L=22072)


def score_call(t, s, kept, gained, candles, w):
    m = (t-w.begin)//M
    entry = candles[m+1]
    p = entry.px[0] if entry else None
    exits = [candles[m+k] for k in (30,45,60)]
    prices = [x.px[3] if x else None for x in exits]
    right = [int((z-p)*s > 0) if p and z else None for z in prices]
    abs14 = gross = net = stress = None
    if right[0] is not None:
        ratio = prices[0]/p
        gross = (prices[0]-p)*s*1e4/p
        abs14 = int(abs(gross) >= 14-1e-9)
        net = gross - 7*(1+ratio)
        stress = gross - 15*(1+ratio)
    return (t,s,kept,gained,p,*prices,*right,abs14,gross,net,stress)


def sample_weights(days, seed):
    b = np.random.default_rng(seed).integers(days,size=(10000,(days+6)//7))
    ix = ((b[:,:,None]+np.arange(7))%days).reshape(10000,-1)[:,:days]
    return np.asarray([np.bincount(rep,minlength=days) for rep in ix])


def ratios(x):
    # Each row holds daily counts and sums, never means of nonempty days.
    k,r,ak,ar,dk,dr,rejected = x.T
    with np.errstate(invalid="ignore",divide="ignore"):
        return np.column_stack((ak/k-ar/r,dk/k-dr/r,-rejected/(k+r)))


def finite(x):
    return float(x) if np.isfinite(x) else None


def test(stats, w, coverage, kept_net):
    weights = sample_weights(w.days,SEED[w.name])
    drawn = ratios(weights @ stats)
    point = ratios(stats.sum(0,keepdims=True))[0]
    enough = bool(min(stats[:,:2].sum(0)) >= 50 and coverage >= .99)
    tests = []
    for k,name in enumerate(("magnitude","direction","net_per_issued")):
        valid = drawn[np.isfinite(drawn[:,k]),k]
        low,high = np.quantile(valid,[1/240,239/240]) if len(valid) else (None,None)
        verdict = ("INSUFFICIENT" if not enough or len(valid)<9900
                   else "PASS" if low>0 and (k!=2 or kept_net>0) else "FAIL")
        tests.append((name,finite(point[k]),low,high,len(valid),verdict))
    return tests


def describe(a):
    # T,side,keep,gained,p1,c31,c46,c61,d30,d45,d60,abs14,gross,net,stress
    rows = []
    k, g = a[:,2]==1, a[:,3]==1
    priced = np.isfinite(a[:,8])
    for name,mask in (("all",np.ones(len(a),bool)),("keep",k),("reject",~k),
                      ("common",~g),("gained",g),("gain_keep",g & k),
                      ("long",a[:,1]==1),("short",a[:,1]==-1)):
        b = a[mask & priced]
        right = []
        for col in (8,9,10):
            d = a[mask & np.isfinite(a[:,col]),col]
            right.extend((len(d),int(d.sum()),float(d.mean()) if len(d) else None))
        means = [float(b[:,i].mean()) if len(b) else None for i in (11,12,13,14)]
        rows.append((name,int(mask.sum()),*right,*means))
    return rows


def evaluate(w,archive,frozen,out):
    data,_,_ = read(archive,w)
    _,prices,_ = reconcile(data["swap"],data["minute"])
    ledger = []
    with gzip.open(frozen/"clock.csv.gz","rt") as f:
        grid = list(csv.DictReader(f))
        assert len(grid)==w.days*288
        for n,row in enumerate(grid):
            t = int(row["T"])
            assert t == w.start+n*F
            if row["H"] in ("-1","1"):
                ledger.append(score_call(t,int(row["H"]),int(row["keep"]),
                                         int(not row["R"]),prices,w))
    a = np.array(ledger,dtype=float).reshape(-1,15)
    stats = np.zeros((w.days,7))
    for t,_,k,_,_,_,_,_,right,_,_,large,_,net,_ in ledger:
        if right is not None:
            stats[(t-w.start)//DAY] += [k,1-k,k*large,(1-k)*large,
                                         k*right,(1-k)*right,(1-k)*net]
    coverage = stats[:,:2].sum()/max(1,len(ledger))
    summary = describe(a)
    tests = test(stats,w,coverage,summary[1][-2])
    out.mkdir()
    write_table(out/"calls.csv","T side keep gained p1 c31 c46 c61 d30 d45 d60 abs14 "
                "gross_bp net_bp stress_bp",ledger)
    write_table(out/"summary.csv","group issued n30 right30 acc30 n45 right45 acc45 "
                "n60 right60 acc60 abs14_rate gross_bp net_bp stress_bp",summary)
    write_table(out/"tests.csv","metric estimate low high valid verdict",tests)
    print(w.name,len(ledger),coverage,tests)
    return {r[0]:r[-1] for r in tests}


def main(archive,frozen,dest):
    assert __debug__
    proof = json.loads((frozen/"verdict.json").read_text())
    assert proof["archive_sha256"] == digest(archive)
    dest.mkdir()
    decisions = {}
    for w in WINDOWS:
        assert proof["clocks"][w.name] == digest(frozen/w.name/"clock.csv.gz")
        decisions[w.name] = evaluate(w,archive,frozen/w.name,dest/w.name)
    joint = {}
    for metric in decisions["E"]:
        values = {d[metric] for d in decisions.values()}
        joint[metric] = ("INSUFFICIENT" if "INSUFFICIENT" in values
                         else "PASS" if values=={"PASS"} else "FAIL")
    write_json(dest/"verdict.json",dict(H=proof["H"], diagnostic_only=proof["H"]!="PASS",
                                        segments=decisions, both=joint))


if __name__ == "__main__":
    main(*map(Path,sys.argv[1:]))
