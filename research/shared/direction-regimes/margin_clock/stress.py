"""Deterministic stress checks on artificial inputs. These are software tests, not forecast observations."""
from pathlib import Path
import subprocess
import sys
import numpy as np

from . import pair, clock, cuts, audit_lock


def trades(decoder):
    t = 1701388800000
    def use(lines):
        return subprocess.run([str(decoder.resolve()), str(t)], input="".join(lines), text=True,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=10)
    good = [f"1,100.010000,0.5,50.005,{t+9999},False\n", f"2,102.0,1,102,{t+9999},True\n",
            f"3,103.10,2,206.20,{t+70000},True\n", f"4,105,2,210,{t+86399999},True\n"]
    result = use(good)
    assert result.returncode == 0
    lines = result.stdout.strip().splitlines()
    assert len(lines) == 1441 and lines[1] == "0,1,9999,10001,2" and lines[2] == "1,3,10000,10310,1"
    assert lines[3] == "2,0,60000,0,0" and lines[-1] == "1439,4,59999,10500,1"
    bad = [good[::-1], [good[0]]*2, [], [good[0].replace("100.010000", "100.010001")],
           [good[0].replace(str(t+9999), str(t-1))], [good[0].replace(str(t+9999), str(t+86400000))]]
    assert all(use(c).returncode for c in bad)
    print("OK: raw UTC first, last, tied trades, missing, 9999/10000 ms, six invalid cases")


def tied_histories(rng):
    for _ in range(30):
        n = int(rng.integers(34562, 61000))
        d = np.arange(n)*5
        good = rng.random(n) > .33
        v = rng.integers(-96, 97, n)
        a, b = clock.rank(d[good], v[good])
        x, y = audit_lock.independently_rank(good, v)
        assert np.array_equal(a, x[good]) and np.array_equal(b, y[good])
    print("OK: 30 paired 120-day window trials under heavy ties and missing data")


def prefixes(rng):
    for _ in range(1000):
        a = rng.integers(-5, 6, int(rng.integers(1, 200)))
        early, _ = pair.choose(a)
        prefix = int(rng.integers(1, len(a)+1))
        assert np.array_equal(early[:prefix], pair.choose(a[:prefix])[0])
        assert (early[:len(a)//2*2].reshape((-1, 2)).sum(1) == 1).all()
        for k in range(0, len(a), 2):
            prev = sorted(abs(a[max(0, k-40):k]))
            assert early[k] == (abs(a[k]) > (prev[len(prev)//2] if prev else 0))
    print("OK: 1000 random prefixes, one decision per complete pair")


def thresholds(rng):
    for _ in range(500):
        n = int(rng.integers(1, 18))
        score = rng.integers(-5, 6, n)
        a, b = rng.integers(-1, 2, (2, n))
        goal = int(rng.integers(1, n+1))
        found = cuts.envelope(score, a, b, goal)
        best, overall, size = None, 0, 0
        for long in range(1, 7):
            for short in range(1, 7):
                active = (score >= long) | (score <= -short)
                chosen = active.sum()
                hit = min((score[active]*end[active] > 0).sum() for end in (a, b))
                if hit*10 >= 7*chosen:
                    overall = max(overall, chosen)
                if chosen >= goal:
                    best = max(best or 0, float(hit/chosen))
                if all(10*(score[m]*end[m] > 0).sum() >= 7*m.sum()
                       for end in (a, b) for m in (score >= long, score <= -short)):
                    size = max(size, chosen)
        assert best == found["ceiling"] or (best is None and np.isnan(found["ceiling"]))
        assert overall == found["overall70"] and size == found["sides70"]
    print("OK: 500 exhaustive threshold grids with ties and unavailable sides")


if __name__ == "__main__":
    if not __debug__:
        raise ValueError("Do not disable assertions")
    rng = np.random.default_rng(395276)
    trades(Path(sys.argv[1]))
    tied_histories(rng)
    prefixes(rng)
    thresholds(rng)
