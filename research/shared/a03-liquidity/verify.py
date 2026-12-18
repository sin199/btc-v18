"""Independent candle, alert, eligibility, fee and cooldown checks."""
import argparse
import csv
from pathlib import Path
import sys
from model import HERE, A02, NEW, BASE, snapshot, levels, labels, D
sys.path.insert(0, str(HERE.parent / "notice-audit"))
import audit
import numpy as np
import pandas as pd


def check_design(b):
    z, _ = levels(b)
    # Test UTC rollover, a partial day, a fold boundary and the last row.
    for end in (275*D-1, 275*D, 305*D+32, 335*D-1, len(b)-1):
        prefix, _ = levels(b[:end+1])
        pd.testing.assert_frame_equal(prefix.tail(25), z.iloc[end-24:end+1], check_exact=True)
    # Rebuild from raw slices, including repeated visits to previous-day levels.
    for j in np.r_[np.arange(185*D, len(b)-1, 101), np.arange(305*D-3, 305*D+3)]:
        for size in (12, 48, D):
            stop = j//D*D if size == D else j
            for sign, col, tag in [(1, 2, "hi"), (-1, 3, "lo")]:
                p = f"{tag}{size}_"
                x = sign*b[stop-size:stop, col]
                bound = max(x)
                seen = any(sign*b[stop:j, col] > bound)
                if size == D:
                    assert z.at[j, p+"spent"] == seen
                else:
                    prev = max(sign*b[j-2*size:j-size, col])
                    assert z.at[j, p+"equal"] == (abs(prev-bound) <= abs(bound)*0.0003)
                fresh = sign*b[j, col] > bound and not seen
                broken = sign*b[j, 4] > bound
                hold = sign*b[j+1, 4] > bound
                assert z.at[j, p+"break"] == (fresh and broken)
                assert z.at[j, p+"wick"] == (fresh and not broken)
                assert z.at[j+1, p+"held"] == (fresh and broken and hold)
                assert z.at[j+1, p+"failed"] == (fresh and broken and not hold)
                assert z.at[j+1, p+"rebreak"] == (fresh and not broken and hold)


def check_labels(b):
    target = labels(b)
    truth = np.zeros_like(target)
    c = b[:, 4]
    prev = {1: -1, -1: -1}
    for e in range(12, len(c)):
        change = (c[e]-c[e-12])/c[e-12]
        if abs(change) < .01-1e-12:
            continue
        d = 1 if change > 0 else -1
        last, prev[d] = prev[d], e
        if e < 24 or e-last <= 12:
            continue
        for i in range(e-12, e-1):
            if d*(c[i+1]-c[e-12]) >= (.0025-1e-12)*c[e-12]:
                break
            if d*(c[e]-c[i]) < (.0075-1e-12)*c[i]:
                continue
            if d*(c[e]-b[i+2, 1]) >= (.005-1e-12)*b[i+2, 1]:
                truth[i, int(d < 0)] = 1
    np.testing.assert_array_equal(target, truth)


def check_breaks(b, index, tape):
    by_j = set(index)
    expected = []
    for j in index:
        if j+1 not in by_j or (expected and j <= expected[-1][0]+12):
            continue
        high, low = max(b[j-48:j, 2]), min(b[j-48:j, 3])
        if b[j, 2] > high and b[j, 3] < low:
            continue
        if b[j, 4] > high:
            expected.append((j, 1, high, b[j+1, 4] > high))
        if b[j, 4] < low:
            expected.append((j, -1, low, b[j+1, 4] < low))
    assert len(tape) == 4*len(expected)
    for policy in ("immediate", "delayed", "held_only", "reverse_failed"):
        for row, (j, s, edge, ok) in zip(tape[tape.policy == policy].itertuples(), expected, strict=True):
            assert (row.j, row.side, row.boundary, row.held) == (j, s, edge, ok)
            d = s if ok else {"held_only": 0, "reverse_failed": -s}.get(policy, s)
            i = j + int(policy != "immediate")
            assert row.action == d and row.i == i and row.end == b[j+12, 4]
            if not d:
                assert row.net_bp == 0 and np.isnan(row.entry) and np.isnan(row.invalid)
                continue
            assert row.entry == b[i+2, 1]
            inv = next((k for k in range(i+1, j+13) if (s*(b[k, 4]-edge)>0) != (s == d)), None)
            assert np.isnan(row.invalid) if inv is None else row.invalid == inv
            x, y = 1+d*.0002, row.end/row.entry*(1-d*.0002)
            assert abs(10000*d*(y-x)-5*(x+y)-row.net_bp) < 1e-8


def verify(source, dest):
    def raw(name):
        with (source/f"{name}.csv").open() as f:
            return list(csv.DictReader(f))

    alerts, refs = raw("alerts"), raw("events")
    trace = pd.read_csv(source/"decisions.csv.gz", float_precision="round_trip")
    summary = pd.read_csv(source/"summary.csv")
    frozen = pd.read_csv(A02/"results/summary.csv")
    tape = pd.read_csv(source/"breaks.csv", float_precision="round_trip")
    folds = pd.read_csv(source/"folds.csv")
    assert (folds.fit_label_end < folds.cal_start).all() and (folds.cal_end < folds.test_start).all()
    totals, detail = [], []
    for k in ("bn", "okx"):
        b, _, valid, _ = snapshot(k)
        check_design(b)
        check_labels(b)
        t = trace[trace.market == k]
        ix = np.flatnonzero(valid & (np.arange(len(b)) >= audit.START) & (np.arange(len(b)) < len(b)-12))
        np.testing.assert_array_equal(t.i, ix)
        check_breaks(b, ix, tape[tape.market == k])
        universe = list(audit.windows(b))
        for m in BASE + NEW:
            def select(records):
                return [r for r in records if r["market"] == k and r["method"] == m]
            sent = select(alerts)
            decisions = t.loc[t[m] != 0, ["i", m]].to_numpy().tolist()
            assert decisions == [[int(a["i"]), int(a["s"])] for a in sent]
            if m in NEW:
                previous = -10
                for j, u, v, cut, s, why in t[["i", m+"_up", m+"_dn", m+"_cut",
                                                m, m+"_why"]].itertuples(index=False, name=None):
                    reason = ("tie" if u == v else "below" if max(u, v) < cut else
                              "cooldown" if j-previous <= 6 else "sent")
                    assert why == reason and (s == (1 if u > v else -1) if why == "sent" else s == 0)
                    if s:
                        previous = j
            total, rows = audit.audit(b, universe, sent, select(refs), dict(market=k, method=m))
            record = summary.query("market == @k and method == @m and side == 0").iloc[0]
            for name in ("events", "alerts", "hits", "early", "accuracy", "unmatched_rate", "net_bp"):
                expected = record["mean_net_bp" if name == "net_bp" else name]
                assert abs(total[name]-expected) < 1e-9
            if m in BASE:
                orig = frozen.query("market == @k and method == @m and side == 0").iloc[0]
                np.testing.assert_allclose(record.iloc[2:].astype(float), orig.iloc[2:].astype(float))
            totals.append(total)
            detail.extend(rows)
    dest.mkdir(exist_ok=False, parents=True)
    pd.DataFrame(totals).to_csv(dest/"totals.csv", index=False)
    pd.DataFrame(detail).to_csv(dest/"misses.csv", index=False)
    print("PASS", len(trace), "decision times,", len(tape), "policy outcomes,", len(detail), "event rows")


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Run with assertions enabled")
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    verify(args.input, args.output)
