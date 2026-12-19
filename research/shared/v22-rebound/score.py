"""Offline, fixed-time V22-06 scoring. See PLAN.md and INPUT.md."""
import json
from pathlib import Path
import sys

import numpy as np

from feed import BEGIN, DAY, M, START, STOP, TIMES, read, sha, state, write

N = 180
TEST = TIMES >= START
DAYS = (TIMES-START)//DAY


def nearest(i, eligible, size, vol):
    # At T+31, all controls have ended at or before T-3 minutes.
    candidates = np.flatnonzero(
        eligible & (TIMES >= TIMES[i]-28*DAY) & (TIMES <= TIMES[i]-65*M)
        & ((TIMES % DAY)//(DAY//4) == (TIMES[i] % DAY)//(DAY//4)))
    distance = np.abs(size[candidates]-size[i]) + np.abs(vol[candidates]-vol[i])
    selected = []
    for k in np.lexsort((-candidates, distance)):
        j = candidates[k]
        if all(abs(j-p) >= 13 for p in selected):
            selected.append(j)
            if len(selected) == 20:
                break
    return selected


def draw():
    starts = np.random.default_rng(2206).integers(0, N, (10000, 26))
    sample = (starts[:, :, None]+np.arange(7)).reshape(10000, -1)[:, :N] % N
    return np.array([np.bincount(row, minlength=N) for row in sample])


def boot(y, mask, weights):
    days = DAYS[mask]
    n = weights @ np.bincount(days, minlength=N)
    sums = weights @ np.bincount(days, weights=y[mask], minlength=N)
    return np.divide(sums, n, out=np.full(len(n), np.nan), where=n > 0)


def mean(x, mask):
    return float(x[mask].mean()) if mask.any() else None


def value(x):
    return x if np.isfinite(x) else None


def clean(mask):
    keep = np.zeros(len(mask), dtype=bool)
    prior = -13
    for i in np.flatnonzero(mask):
        if i >= prior+13:
            keep[i] = True
            prior = i
    return keep


def groups(mask, direction):
    return dict(all=mask, first90=mask & (DAYS < 90), last90=mask & (DAYS >= 90),
                long=mask & (direction == 1), short=mask & (direction == -1),
                spaced65=clean(mask))


def main(archive, frozen, dest):
    assert __debug__ and STOP-START == N*DAY
    hashes = json.loads((frozen/"quality.json").read_text())
    assert hashes["archive"] == sha(archive) and hashes["clock"] == sha(frozen/"clock.csv.gz")
    data, _, _ = read(archive)
    t, r, vol, s = np.genfromtxt(frozen/"clock.csv.gz", delimiter=",", skip_header=1).T
    assert np.array_equal(t, TIMES)
    rr, vv = state(data["swap"])
    assert np.array_equal(np.nan_to_num(r, nan=-1), rr)
    np.testing.assert_allclose(vol, vv, rtol=1e-13, atol=1e-13)
    bars = data["minute"]
    j = (TIMES-BEGIN)//M
    p0, p30, p45, p60 = bars[j+1, 0], bars[j+30, 3], bars[j+45, 3], bars[j+60, 3]
    start, end = bars[j+32, 0], bars[j+61, 3]
    first = p30-p0
    direction = -np.sign(first)
    size = np.abs(first)/p0*1e4
    move = end-start
    gross = move/start*1e4
    unit = 1+end/start
    due = np.isfinite(move)
    common = TEST & np.isfinite(r+first)
    priced = common & due
    a = priced & (first != 0)
    rang = a & (r == 1)
    other = a & (r == 0)
    model = np.abs(s) == 1
    missed = model & (s*first <= 0)
    targets = common & missed & (r == 1)
    controls = (s == 0) & (r == 1) & due
    refs = np.full(len(t), np.nan)
    pairs = []
    # Matching does not read the new leg of the target.
    for i in np.flatnonzero(targets):
        ok = controls & (first*s[i] <= 0)
        sel = nearest(i, ok, size, vol)
        for k, ix in enumerate(sel):
            pairs.append((TIMES[i], k+1, TIMES[ix], int(s[i]), int(s[i]*move[ix] > 0)))
        if len(sel) == 20:
            refs[i] = np.mean(s[i]*move[sel] > 0)
    paired = targets & due & np.isfinite(refs)
    hit_a, hit_b = direction*move > 0, s*move > 0
    diff = hit_b-refs
    crossed = (TIMES+32*M)//(DAY//3) != (TIMES+62*M)//(DAY//3)
    summary = []
    for name, mask, side in (
        ("A_range", rang, direction), ("A_other", other, direction),
        ("B_matched", paired, s), ("B_range", targets & due, s),
        ("B_other", priced & missed & (r == 0), s),
        ("B_first_right", priced & model & (s*first > 0), s)):
        for group, keep in groups(mask, side).items():
            signed = gross*side
            summary.append((name, group, int(keep.sum()), int((keep & (signed > 0)).sum()),
                            mean(signed > 0, keep), mean(abs(gross), keep),
                            mean(abs(gross) >= 50-1e-9, keep), mean(signed >= 50-1e-9, keep),
                            mean(signed, keep), mean(signed-7*unit, keep),
                            mean(signed-15*unit, keep), int((keep & crossed).sum()),
                            mean(refs, keep) if name == "B_matched" else None))
    initial = []
    for group, mask in groups(TEST & model, s).items():
        for h, price in ((30, p30), (45, p45), (60, p60)):
            valid = mask & np.isfinite(price-p0)
            correct = (price-p0)*s > 0
            initial.append((group, h, mask.sum(), valid.sum(), (valid & correct).sum(),
                            mean(correct, valid)))

    weights = draw()
    a1 = boot(hit_a, rang, weights)
    a0 = boot(hit_a, other, weights)
    b = boot(diff, paired, weights)
    q = dict(grid=int(TEST.sum()), priced=int(priced.sum()), flat=int((priced & (first == 0)).sum()),
             calls_known=int((TEST & np.isfinite(s)).sum()), calls=int((TEST & model).sum()),
             calls_priced=int((model & priced).sum()), targets=int(targets.sum()),
             matched=int(paired.sum()), pairs=len(pairs))
    good = q["priced"] >= .99*q["grid"]
    ga = good and min(rang.sum(), other.sum()) >= 500
    gb = (good and q["calls_known"] >= .99*q["grid"] and q["calls_priced"] >= .99*q["calls"]
          and q["matched"] >= max(100, .95*q["targets"]))
    ar, ao = mean(hit_a, rang), mean(hit_a, other)
    tests = []
    for label, point, results, enough, condition in (
        ("A_gap", ar-ao if ar is not None and ao is not None else None, a1-a0, ga, True),
        ("A_half", ar-.5 if ar is not None else None, a1-.5, ga, True),
        ("B_gap", mean(diff, paired), b, gb, bool(paired.any() and mean(hit_b, paired) > .5))):
        finite = results[np.isfinite(results)]
        lo, hi = np.quantile(finite, [1/120, 119/120]) if len(finite) else (None, None)
        verdict = ("INSUFFICIENT" if not enough or len(finite) < 9900
                   else "PASS" if lo > 0 and condition else "FAIL")
        tests.append((label, point, lo, hi, len(finite), verdict))
    q["A"] = ("INSUFFICIENT" if any(x[-1] == "INSUFFICIENT" for x in tests[:2])
              else "PASS" if all(x[-1] == "PASS" for x in tests[:2]) else "FAIL")
    q["B"] = tests[-1][-1]
    dest.mkdir()
    write(dest/"summary.csv", "group split n right accuracy abs_bp abs50 same50 gross_bp "
          "net_bp stress_bp settlement_crossings control_accuracy", summary)
    write(dest/"initial.csv", "split minutes issued priced right accuracy", initial)
    write(dest/"tests.csv", "test point low high valid verdict", tests)
    write(dest/"pairs.csv.gz", "T rank control_T direction right", pairs)
    write(dest/"ledger.csv.gz", "T range v15 p1 c31 c46 c61 p32 c62 A_direction B_target control_accuracy",
          ((TIMES[i], value(r[i]), value(s[i]), value(p0[i]), value(p30[i]), value(p45[i]),
            value(p60[i]), value(start[i]), value(end[i]), value(direction[i]) if common[i] else None,
            int(targets[i]), value(refs[i])) for i in np.flatnonzero(TEST)))
    (dest/"verdict.json").write_text(json.dumps(q, indent=2, sort_keys=True)+"\n")
    print(q)


if __name__ == "__main__":
    main(*map(Path, sys.argv[1:]))
