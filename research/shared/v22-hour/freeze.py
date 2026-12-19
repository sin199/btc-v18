"""Seal the full decision grids before reading any forward returns."""
from collections import Counter
import json
from math import pi, sqrt
from pathlib import Path
import subprocess
import sys

import numpy as np

from collect import DAY, F, H, WINDOWS
from market import digest, read, reconcile, sources, write_json, write_table

HERE = Path(__file__).resolve().parent


def prefix(usable):
    return np.r_[0, np.cumsum(np.logical_not(usable))]


def availability(swap, index, mark, hours, ix):
    # ix indexes the just-closed five-minute bar. Use the union of inputs
    # across the current and previous six raw predictions, including cooldown.
    trades = prefix([b is not None for b in swap])
    quotes = prefix([a is not None and b is not None for a,b in zip(index,mark,strict=True)])
    hs = prefix([x is not None for x in hours])
    earliest, latest = (ix-5)//12, (ix+1)//12
    assert (earliest >= 150).all() and min(ix) >= 20*288+6
    history = hs[latest] == hs[earliest-150]
    current = trades[ix+1] == trades[ix-150]
    partial = trades[ix+1] == trades[earliest*12]
    basis = quotes[ix+1] == quotes[ix-78]
    volume = np.ones(len(ix),dtype=bool)
    for lag in range(1,21):
        j = ix-288*lag
        volume &= trades[j+1] == trades[j-6]
    needed = current & partial & basis & volume
    return history & needed, dict(recent=~current, partial=~partial, basis=~basis,
                                   volume=~volume, hour=~history)


def run_model(w, history, swaps, data, hs, flags, ix):
    bars = []
    for i in range(ix[-1]+1):
        x = swaps[i]
        features = [*x.px,x.btc,x.usdt] if x else [None]*6
        for key in ("index","mark"):
            quote = data[key][i]
            features.append(quote.px[3] if quote else None)
        bars.append(features)
    payload = dict(first=int(ix[0]),begin=w.begin,rows=bars,
                   hours=[z[:(ix[-1]+1)//12] for z in hs],
                   flags=[x.tolist() for x in flags])
    return json.loads(subprocess.check_output(
        ["node", str(HERE/"model.cjs"),str(history.resolve())],
        input=json.dumps(payload,allow_nan=False,separators=(",",":")).encode()))


def longest(valid):
    longest_gap = length = 0
    for b in valid:
        length = 0 if b else length+1
        longest_gap = max(longest_gap,length)
    return longest_gap


def direction(x):
    return x[0] if x else None


def seal(w, archive, history, out):
    data, http, issues = read(archive,w)
    swaps, _, mismatches = reconcile(data["swap"],data["minute"])
    issues += [("swap", w.begin+i*F, "ohlc_disagreement_or_gap") for i in mismatches]
    r,h,why,masked,bad = sources(data,swaps)
    ix = np.arange((w.start-w.begin)//F-1, (w.stop-w.begin)//F-1)
    assert len(ix) == 288*w.days
    sets = [availability(swaps,data["index"],data["mark"],x,ix) for x in (r,h)]
    (old,rd), (new,hd) = sets
    baseline, native = run_model(w,history,swaps,data,[r,h],[old,new],ix)
    stats = Counter()
    ledger = []
    for k,i in enumerate(ix):
        x,y = baseline[k],native[k]
        assert bool(x) == old[k] and bool(y) == new[k]
        t = int(w.begin+(i+1)*F)
        sigma = y[1] if y else None
        kept = int(sigma*sqrt(2/pi) >= 14) if y and y[0] else None
        stress = conflict = None
        if x and y:
            stats["common"] += 1
            stats["changed"] += int(x[0] != y[0])
            stats["different_sigma"] += int(x[1] != y[1])
            j = (i+1)//12-84
            # A 12-bar hole is inside all 150-hour windows, outside all
            # 145-bar price and 20 same-time volume dependencies. Other
            # inputs are unchanged, so we can reuse an identical evaluation.
            assert (i-5)//12-150 <= j < (i-5)//12
            assert j*12+11 < i-150
            assert all(j*12+11 < i-288*n-6 or j*12 > i-288*n for n in range(1,21))
            assert r[j] is not None and h[j] == r[j]
            stress = int(masked[j] is not None)
            conflict = int(bad[j] is None)
            if stress:
                assert masked[j] == h[j]
                stats["masked_changed"] += int(y[0] != x[0])
            stats["masked_restored"] += stress
            stats["conflict_rejected"] += conflict
        ledger.append((t,direction(x),direction(y),sigma,kept,
                       int(rd["hour"][k]),int(hd["hour"][k]),
                       *(int(hd[z][k]) for z in ("recent","partial","basis","volume")),
                       stress,conflict))
    write_table(out/"clock.csv.gz","T R H sigma keep R_hour_gap H_hour_gap recent_gap "
                "partial_gap basis_gap volume_gap masked_restored conflict_rejected",ledger)
    write_table(out/"hour.csv","open_ms R H reason masked_reason",
                ((w.begin+j*H,*reason) for j,reason in enumerate(why)))
    write_table(out/"issues.csv","feed open_ms reason",issues)
    counts = {k:stats[k] for k in ("common","changed","different_sigma","masked_changed",
                                     "masked_restored","conflict_rejected")}
    counts.update(grid=len(ix), R=int(old.sum()), H=int(new.sum()), gained=int((new & ~old).sum()),
                  lost=int((old & ~new).sum()), R_max_gap=longest(old), H_max_gap=longest(new),
                  R_calls=sum(bool(direction(x)) for x in baseline),
                  H_calls=sum(bool(direction(y)) for y in native),
                  H_gained_calls=sum(bool(direction(y)) and not x
                                     for x,y in zip(baseline,native,strict=True)))
    write_json(out/"quality.json",dict(http=http, hours=Counter(row[2] for row in why),
               counts=counts, issues=Counter(f"{k}_{reason}" for k,_,reason in issues),
               unavailable={z:int(b.sum()) for z,b in hd.items()}))
    return counts


def decide(groups):
    safety, usable, enough = True, True, True
    outages = False
    for row in groups.values():
        n = row["grid"]
        enough &= row["common"] >= 1000
        safety &= (row["changed"] == row["masked_changed"] == row["different_sigma"] == 0
                   and row["conflict_rejected"] == row["common"])
        usable &= row["H"] >= max(.99*n,row["R"])
        if n-row["R"] >= 100:
            outages = True
            usable &= 2*row["gained"] >= n-row["R"]
    verdict = ("FAIL" if not safety else "INSUFFICIENT" if not enough or not outages
               else "PASS" if usable else "FAIL")
    return dict(safety_checks=safety, common_support=enough, outage_support=outages,
                availability_checks=usable, H=verdict)


def main(archive,history,dest):
    assert __debug__
    dest.mkdir()
    stats = {}
    for w in WINDOWS:
        path = dest/w.name
        path.mkdir()
        stats[w.name] = seal(w,archive,history,path)
    report = decide(stats)
    report["archive_sha256"] = digest(archive)
    report["clocks"] = {w.name:digest(dest/w.name/"clock.csv.gz") for w in WINDOWS}
    write_json(dest/"verdict.json",report)
    print(stats,report)


if __name__ == "__main__":
    main(*map(Path,sys.argv[1:]))
