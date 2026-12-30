"""Explanatory only. Keep the original Control signs and permute the published Agree mask."""
from collections import Counter, defaultdict
from fractions import Fraction
from math import comb
from pathlib import Path
import sys

from .common import HERE, ensure, verify, write_rows
from .portable import table


def histogram(mask, won, kind):
    n, k, m = len(mask), sum(mask), sum(won)
    if kind == "random":
        return Counter({j: comb(m, j)*comb(n-m, k-j) for j in range(max(0, k+m-n), min(k, m)+1)})
    ensure(kind == "rotation", "reference")
    places = [i for i in range(n) if mask[i]]
    return Counter(sum(won[(i+offset) % n] for i in places) for offset in range(n))


def convolve(a, b):
    dist = Counter()
    for i, c in a.items():
        for j, d in b.items():
            dist[i+j] += c*d
    return dist


def probability(batch, kind):
    strata = defaultdict(list)
    for r in batch:
        strata[r["month"], r["Control"]].append(r)
    all_correct = Counter({0: 1})
    n = immutable = constant = right = flips = new_right = 0
    for records in strata.values():
        rows = sorted(records, key=lambda x: int(x["d"]))
        mask = [r["Agree"] != "0" for r in rows]
        won = [r["Control"] == r["side"] != "0" for r in rows]
        dist = histogram(mask, won, kind)
        k = sum(mask)
        ensure(sum(dist.values()) == (comb(len(mask), k) if kind == "random" else len(mask)), "total mass")
        all_correct = convolve(all_correct, dist)
        n += k
        immutable += k if k == len(mask) else 0
        constant += k if len(dist) == 1 else 0
        right += sum(b and ok for b, ok in zip(mask, won, strict=True))
        new_right += sum(r["Agree"] == r["side"] != "0" for r in rows)
        flips += sum(r["Agree"] != "0" and r["Control"] != r["Agree"] for r in rows)
    denom = sum(all_correct.values())
    chance = Fraction(sum(c for j, c in all_correct.items() if j >= right), denom)
    expected = Fraction(sum(j*c for j, c in all_correct.items()), denom)
    ensure(n > 0 and all_correct[right] > 0, "unreachable observed result")
    return dict(pool=len(batch), selected=n, unmovable=immutable, constant=constant, changed=flips,
                flow_correct=new_right, control_correct=right, expected=float(expected), excess=float(right-expected),
                observed_rate=right/n, reference_rate=float(expected/n), probability=chance)


def omit(batch, key):
    result = []
    months = sorted({r["month"] for r in batch})
    chosen = [r for r in batch if r["Agree"] != "0"]
    volume = Counter(r["month"] for r in chosen)
    for m in months:
        selected = [r for r in chosen if r["month"] != m]
        hit = sum(r["side"] == r["Agree"] for r in selected)
        count = sum(r["side"] != "0" for r in selected)
        ensure(count > 0, "empty remainder")
        result.append(dict(**key, excluded=m, largest=int(volume[m] == max(volume.values())), removed=volume[m],
                           sent=len(selected), resolved=count, correct=hit, rate=hit/count, per_sent=hit/len(selected)))
    return result


def run(dest):
    verify("ORIGIN", "LOCK", "RESULT", "AUDITED", "SUBSET_CODE")
    groups = defaultdict(list)
    for r in table(HERE/"results/paths.csv.gz"):
        if r["minutes"] in ("2", "5"):
            ensure(r["Control"] in ("1", "-1"), "complete signs")
            groups[r["window"], r["clock"], r["minutes"]].append(r)
    rows, checks = [], []
    for (period, clock, lag), data in sorted(groups.items()):
        key = dict(window=period, clock=clock, minutes=lag)
        checks.extend(omit(data, key))
        for sample in ("resolved", "all"):
            ref = [z for z in data if sample == "all" or z["side"] != "0"]
            for kind in ("random", "rotation"):
                rows.append(dict(**key, sample=sample, kind=kind, **probability(ref, kind)))
    ensure(len(rows) == 32, "family size")
    running = Fraction(0)
    for j, row in enumerate(sorted(rows, key=lambda r: r["probability"])):
        value = row.pop("probability")
        running = max(running, min(Fraction(1), value*(len(rows)-j)))
        row.update(tail=float(value), holm=float(running))
    dest.mkdir()
    write_rows(dest/"matched.csv", rows)
    write_rows(dest/"excluded.csv", checks)
    print("diagnostics", len(rows), len(checks))


if __name__ == "__main__":
    run(Path(sys.argv[1]))
