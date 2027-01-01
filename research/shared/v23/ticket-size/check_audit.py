"""Independent LC07 training sensitivity check, using check_fit's least squares."""
import csv
import json
from decimal import Decimal
import sys
from pathlib import Path

import numpy as np

import check_fit as fit
from check_fit import MIN, Q, START, WEEK, require

FIELDS = ["t", *fit.SCORES, *fit.ADD]


def discrepancies(perp, ticks, m, idx, report):
    # Intersect archived disagreements with each half-open lookback.
    conflict = np.flatnonzero(perp[START:, 6] != ticks["count"])
    left = np.searchsorted(conflict, m - 65)
    right = np.searchsorted(conflict, m)
    affected = right > left
    details, unique = {}, set()
    for i in np.flatnonzero(affected):
        minutes = conflict[left[i]:right[i]]
        unique.update(minutes)
        details[i] = {
            "t": int(Q[0] + MIN * m[i]),
            "first_ms": int(Q[0] + MIN * minutes[0]),
            "last_ms": int(Q[0] + MIN * minutes[-1]),
            "minutes": len(minutes),
            "bar_count_sum": int(perp[START + minutes, 6].sum()),
            "archive_count_sum": int(ticks["count"][minutes].sum()),
            "training_blocks": [],
        }
    report["affected_candidates"] = list(details.values())
    report["unique_minutes"] = len(unique)
    report["affected_issued"] = int(affected[idx].sum())
    require((len(details), len(unique), report["affected_issued"]) == (3, 67, 0),
            "unexpected count discrepancy coverage")
    return affected, details


def decisions(alerts, scores, live):
    frame = alerts.copy()
    frame[fit.SCORES] = scores
    frame["fallback"] = (~live).astype(int)
    a = frame["A"].to_numpy()
    p, n = scores.T > 0.10
    frame["P"] = np.where(p, 1, a)
    frame["N"] = np.where(n, 1, a)
    frame["J"] = np.where(n, -a, a)
    frame["R"] = np.where(n, -1, a)
    return frame[fit.COLUMNS]


def rebuild(bars, arc, lc05, lc06, report):
    perp, spot, ticks = fit.inputs(bars, arc, report)
    minutes, high, low, _, edge, x = fit.candidates(perp, spot, report)
    keep = np.searchsorted(minutes, (Q[4] - Q[0]) // MIN)
    m, e = minutes[keep:], edge[keep:]
    t = Q[0] + m * MIN
    a, prior, idx, alerts = fit.frozen(lc05, lc06, t, high[keep:], low[keep:], e, report)
    valid, matrices = fit.designs((perp, spot), m, x[keep:], e, prior)
    affected, details = discrepancies(perp, ticks, m, idx, report)
    scores = np.full((2, len(idx), len(matrices)), np.nan)
    ledger = []
    for k in range(6, 12):
        start, stop = np.searchsorted(t, [Q[k - 2], Q[k] - WEEK])
        quoted, outcomes = fit.targets(perp[START:], ticks, m[start:stop])
        pool = start + np.flatnonzero(quoted & valid[start:stop])
        for direction in (-1, 1):
            base = pool[a[pool] == direction]
            reduced = base[~affected[base]]
            for i in base[affected[base]]:
                details[i]["training_blocks"].append(k)
            ledger.append({"block": k, "a": direction, "before": len(base), "after": len(reduced)})
            require(len(reduced) >= 500, "insufficient training cases after exclusion")
            test = (alerts["block"].to_numpy() == k) & (a[idx] == direction) & valid[idx]
            for run, train in enumerate((base, reduced)):
                target = -direction * outcomes[train - start]
                for j, design in enumerate(matrices):
                    scores[run, test, j] = fit.ridge(design[train], target, design[idx[test]])
    require(np.isfinite(scores[:, valid[idx]]).all(), "incomplete fit")
    report["training"] = ledger
    report["training_rows_excluded"] = sum(r["before"] - r["after"] for r in ledger)
    require(report["training_rows_excluded"] == sum(len(r["training_blocks"]) for r in details.values()),
            "training exclusion count mismatch")
    return [decisions(alerts, s, valid[idx]) for s in scores]


def verify(expected, audit, report):
    report["audit_sha256"] = fit.digest(audit)
    with audit.open("r", encoding="utf-8", newline="") as f:
        reader = csv.reader(f, strict=True)
        require(next(reader, None) == FIELDS, "audit header mismatch")
        rows = list(reader)
    report["audit_rows"] = len(rows)
    require(len(rows) == len(expected) == 497, "wrong audit length")
    bad = dict.fromkeys(FIELDS, 0)
    for row, ref in zip(rows, expected[FIELDS].itertuples(index=False, name=None)):
        require(len(row) == len(FIELDS), "audit row width mismatch")
        for field, value, desired in zip(FIELDS, row, ref):
            if field in fit.SCORES:
                matches = (value == "" if np.isnan(desired) else
                           Decimal(value) == Decimal(str(desired)) and float(value) == desired)
            else:
                matches = value == str(desired)
            bad[field] += int(not matches)
    report["audit_mismatches"] = bad
    require(not any(bad.values()), "sensitivity predictions differ")


def changes(base, reduced, report):
    # Compare in ten-decimal units to avoid subtraction roundoff.
    maximum = {}
    for field in fit.SCORES:
        pair = np.column_stack((base[field], reduced[field]))
        pair = pair[np.isfinite(pair).all(axis=1)]
        before, after = np.rint(pair * 10**10).astype(np.int64).T
        maximum[field] = int(np.max(np.abs(after - before), initial=0)) / 10**10
    report["max_abs_score_change"] = maximum
    report["changed_sides"] = {field: int((base[field] != reduced[field]).sum()) for field in fit.ADD}


def main():
    if len(sys.argv) != 8:
        raise SystemExit("usage: python check_audit.py BARS ARC LC05_CALLS LC06_CALLS LC07_CALLS AUDIT_CSV REPORT_JSON")
    bars, arc, lc05, lc06, original, audit, dest = map(Path, sys.argv[1:])
    report = {"passed": False}
    try:
        base, reduced = rebuild(bars, arc, lc05, lc06, report)
        fit.compare(base, original, report)
        verify(reduced, audit, report)
        changes(base, reduced, report)
        report["passed"] = True
    finally:
        with dest.open("x", encoding="utf-8") as f:
            json.dump(report, f, indent=2, allow_nan=False)
            f.write("\n")


if __name__ == "__main__":
    main()
