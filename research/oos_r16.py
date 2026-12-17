"""R16-OOS research-only runner. No network, orders, or deployment changes."""
import argparse
import hashlib
import importlib.metadata as md
import json
import os
import subprocess
import tempfile
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

import simulate as sim
import integrity
import score
import evaluate as ev

ROOT = Path(__file__).resolve().parent
BASE = "9c664438a891a886f4920d61b5425d5cbe3adfa7"
D, F, T, N = 288, 300000, 1765843200000, 365 * 288
ARCHIVE_END = T + N * F
MARKETS = ("bn", "okx")
MODELS = ("R15", "Neutral", "Price")
LEGACY = ("R9", "R13", "R14")
TESTS = (("upRec", "R14"), ("dnRec", "R14"), ("f", "R9"),
         ("acc", "R13"), ("net", None))
RAW = ("binance.bin", "okx.bin", "minute.npz", "okx-minute.npz",
       "micro.csv", "depth.csv")
SOURCES = ("common.py", "train.py", "integrity.py", "score.py",
           "simulate.py", "evaluate.py", "paths.cpp", "plan.md",
           "plan.sha", "requirements.txt", "CHECKSUMS", "ref.csv",
           "ref/summary.csv", "ref/tests.csv", "ref/brier.csv")
CODE = ("oos_r16.py", "test_oos_r16.py", "R16-OOS.md")


def require(cond, msg):
    if not cond:
        raise ValueError(msg)


def sha(p):
    with Path(p).open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def hashes(root, names):
    return {n: sha(root / n) for n in names}


def now_ms():
    return int(datetime.now(timezone.utc).timestamp() * 1000)


def millis(s):
    t = pd.Timestamp(s)
    require(t.tzinfo is not None, "UTC offset required")
    return int(t.timestamp() * 1000)


def environment():
    return {p: md.version(p) for p in ("numpy", "pandas", "scipy", "scikit-learn")}


def verify_archive():
    require(sha(ROOT / "CHECKSUMS") == "1b0febda682810c333f8d48d86d48318a9c6f89b292eeb075b3b7f4a699fd40e",
            "pinned CHECKSUMS changed")
    expected = dict((n, h) for h, n in
                    (s.split("  ", 1) for s in (ROOT / "CHECKSUMS").read_text().splitlines()))
    for n in (*RAW, *[n for n in SOURCES if n != "CHECKSUMS"]):
        require(sha(ROOT / n) == expected[n], f"archive checksum mismatch: {n}")
    require(environment() == dict(line.split("==") for line in
            (ROOT / "requirements.txt").read_text().splitlines()), "dependency versions differ")


def write_json(p, obj):
    def clean(x):
        if isinstance(x, dict):
            return {k: clean(v) for k, v in x.items()}
        if isinstance(x, (list, tuple)):
            return [clean(v) for v in x]
        if isinstance(x, np.generic):
            return clean(x.item())
        if isinstance(x, float) and not np.isfinite(x):
            return None
        return x
    with Path(p).open("x", encoding="utf8") as f:
        json.dump(clean(obj), f, indent=2, allow_nan=False)
        f.write("\n")


@contextmanager
def working(directory, n):
    old = Path.cwd()
    old_n = sim.N, integrity.N, score.N, score.A
    os.chdir(directory)
    sim.N, integrity.N, score.N = n, n, n
    try:
        yield
    finally:
        sim.N, integrity.N, score.N, score.A = old_n
        os.chdir(old)


def compiler(directory):
    subprocess.run(["g++", "-O3", "-std=c++17", "-fPIC", "-shared",
                    str(ROOT / "paths.cpp"), "-o", str(directory / "calc.so")], check=True)


def read_bars(path, k, first, count):
    width = 10 if k == "bn" else 9
    raw = np.fromfile(path, dtype="<f8")
    require(raw.size == count * width, f"{path}: unexpected bar count")
    b = raw.reshape(count, width)
    validate_bars(b, first)
    return b


def validate_bars(b, first):
    require(np.isfinite(b).all(), "nonfinite bars")
    require(np.array_equal(b[:, 0], first + F * np.arange(len(b))), "bar gap/order")
    require((b[:, 1:] > 0).all() if b.shape[1] == 9 else
            ((np.delete(b[:, 1:], 6, axis=1) > 0).all()
             and (b[:, 7] >= 0).all() and (b[:, 7] <= b[:, 5]).all()), "invalid price/volume")
    require((b[:, 2] >= np.maximum(b[:, 1], b[:, 4])).all()
            and (b[:, 3] <= np.minimum(b[:, 1], b[:, 4])).all(), "invalid OHLC")


def concatenate_inputs(future, directory, count):
    """Append only; historical bytes and frozen files are never overwritten."""
    for name, keys, width in (("minute.npz", ("v", "buy", "c"), (5,)),
                              ("okx-minute.npz", ("a",), (5, 12))):
        with np.load(ROOT / name, allow_pickle=False) as a, np.load(future / name, allow_pickle=False) as b:
            require(set(b.files) == set(keys), f"{name}: schema")
            values = {}
            for key in keys:
                old, new = a[key], b[key]
                require(new.shape == (count, *width), f"{name}/{key}: shape")
                values[key] = np.concatenate([old, new])
            np.savez(directory / name, **values)
    for name in ("micro.csv", "depth.csv"):
        a, b = pd.read_csv(ROOT / name), pd.read_csv(future / name)
        require(list(a.columns) == list(b.columns) and len(a) == N and len(b) == count,
                f"{name}: schema/length")
        # These are position-aligned legacy tables. If an i field exists it must
        # be the absolute row index, not a new sample-local row number.
        if "i" in b:
            require(np.array_equal(b.i, np.arange(N, N + count)), f"{name}: i mismatch")
        pd.concat([a, b], ignore_index=True).to_csv(directory / name, index=False)


def params(X, b, tr):
    rms = np.maximum(1e-10, np.sqrt(np.mean(X[tr] ** 2, 0)))
    x = np.clip(X[tr] / rms, -5, 5)
    s = np.sign(b[tr + 12, 4] - b[tr + 2, 1])
    zeros = np.flatnonzero(s == 0)
    w = np.where(s == 0, .25, .5)
    f = sim.LogisticRegression(C=.001, fit_intercept=False, max_iter=500,
                               tol=1e-9, random_state=1815)
    f.fit(np.vstack([x, -x, x[zeros], -x[zeros]]),
          np.r_[s >= 0, s < 0, np.zeros(len(zeros)), np.ones(len(zeros))],
          sample_weight=np.r_[w, w, w[zeros], w[zeros]])
    require(f.n_iter_[0] < 500, "fit did not converge")
    return {"rms": rms.tolist(), "w": f.coef_[0].tolist()}


def probabilities(X, spec):
    from scipy.special import expit
    return expit(np.clip(X / spec["rms"], -5, 5) @ np.asarray(spec["w"]))


def weighted(counts, p):
    return (counts[:, :2] + (2 * p[:, None] - 1) * counts[:, 2:]) / 2048


def fit_frozen(b, sigma, price, full, valid, j=365):
    t = np.arange(len(b))
    tr = np.flatnonzero(valid & (t >= (j - 90) * D) & (t + 12 < (j - 30) * D))
    cal = np.flatnonzero(valid & (t >= (j - 30) * D) & (t + 12 < j * D))
    require(len(tr) >= 1024 and len(cal) > 0, "insufficient freeze data")
    ids = np.sort(np.random.default_rng(181500 + j).choice(tr, 1024, replace=False))
    past, vol, bank = sim.makepaths(b, sigma, ids, cal)
    counts = sim.native(past, vol, bank)
    model = {"bank": bank.tolist(), "bank_i": ids.tolist(),
             "train_last_label": int(tr[-1] + 12), "cal_last_label": int(cal[-1] + 12),
             "training_n": len(tr), "calibration_n": len(cal), "models": {}}
    for name, X in (("R15", full), ("Neutral", None), ("Price", price)):
        spec = params(X, b, tr) if X is not None else {}
        p = probabilities(X[cal], spec) if X is not None else np.full(len(cal), .5)
        if X is not None:
            require(np.allclose(p, sim.fit(X, tr, cal, b), rtol=1e-12, atol=1e-12),
                    "model export parity failed")
        spec["cut"] = float(np.quantile(weighted(counts, p).max(1), .98))
        model["models"][name] = spec
    return model


def legacy_hashes(directory):
    if directory is None:
        return {}
    root = Path(directory)
    return {k: {m: sha(root / f"{k}-{m}.zip") for m in LEGACY} for k in MARKETS}


def capture_mask(path, k, begin, stop):
    """Receipt assertions, not trusted timestamp proof; late/missing is unavailable."""
    tab = pd.read_csv(path)
    require(set(tab.columns) == {"venue", "open_ms", "ready_ms"}, "capture schema")
    require(set(tab.venue) == set(MARKETS), "capture venues")
    q = tab[tab.venue == k]
    expected = T + np.arange(begin, stop)*F
    require(np.array_equal(q.open_ms.to_numpy(), expected), "capture missing/duplicate/reordered bars")
    ready = q.ready_ms.to_numpy(dtype=float)
    require(np.isnan(ready).all() or (ready[~np.isnan(ready)] >= expected[~np.isnan(ready)]+F).all(),
            "capture before close")
    return np.isfinite(ready) & (ready <= expected+F+90000)


def legacy_signals(path, k, begin, stop, hashes):
    """Read ONLY prospectively produced decisions of the actual frozen legacy artifacts."""
    tab = pd.read_csv(path)
    require(set(tab.columns) == {"venue", "model", "open_ms", "recorded_ms", "side", "artifact_sha256"},
            "legacy schema")
    require(set(tab.venue) == set(MARKETS) and set(tab.model) == set(LEGACY), "legacy model/venue set")
    expected = T + np.arange(begin, stop)*F
    out = {}
    for name in LEGACY:
        q = tab[(tab.venue == k) & (tab.model == name)]
        require(np.array_equal(q.open_ms.to_numpy(), expected), "legacy missing/duplicate/reordered bars")
        require((q.artifact_sha256 == hashes[k][name]).all(), "legacy artifact mismatch")
        require(q.side.isin([-1,0,1]).all(), "legacy side")
        require(((q.recorded_ms >= expected+F) & (q.recorded_ms <= expected+F+90000)).all(),
                "legacy decision not timely")
        mask = q.side.to_numpy() != 0
        out[name] = (np.arange(begin,stop)[mask], q.side.to_numpy(dtype=int)[mask])
    return out


def freeze(start, output, legacy_artifacts=None):
    verify_archive()
    start = millis(start)
    require(start % (D * F) == 0 and start > now_ms() and start >= ARCHIVE_END,
            "start must be a future complete UTC day")
    frozen = {"version": "R16-OOS", "base": BASE, "start_ms": start,
              "archive_end_ms": ARCHIVE_END, "end_ms": start + 90 * D * F,
              "environment": environment(), "files": hashes(ROOT, (*RAW, *SOURCES, *CODE)),
              "models": {}, "legacy_artifacts": legacy_hashes(legacy_artifacts)}
    with tempfile.TemporaryDirectory() as tmp:
        p = Path(tmp)
        compiler(p)
        for n in RAW:
            (p / n).symlink_to(ROOT / n)
        with working(p, N):
            for k in MARKETS:
                b = sim.load(k)
                frozen["models"][k] = fit_frozen(b, *sim.factors(b, k))
    frozen["frozen_at_ms"] = now_ms()
    require(frozen["frozen_at_ms"] < start, "freeze missed start")
    write_json(output, frozen)
    print("Freeze SHA-256:", sha(output), "Externally timestamp this digest BEFORE start.")


def replay(b, sigma, price, full, valid, model, begin, stop):
    ix = np.flatnonzero(valid & (np.arange(len(b)) >= begin) & (np.arange(len(b)) < stop))
    require(len(ix) > 0, "no valid full-feature evaluation bars")
    past = np.log(b[ix[:, None] + np.arange(-23, 1), 4] / b[ix, None, 4])
    counts = sim.native(past, sigma[ix], np.asarray(model["bank"]))
    signals, probs = {}, {}
    for name, X in (("R15", full), ("Neutral", None), ("Price", price)):
        spec = model["models"][name]
        p = probabilities(X[ix], spec) if X is not None else np.full(len(ix), .5)
        v = weighted(counts, p)
        d = v[:, 0] - v[:, 1]
        sel = (v.max(1) >= spec["cut"]) & (d != 0)
        take = score.cold(ix[sel])
        signals[name] = (take, np.sign(d[np.searchsorted(ix, take)]).astype(int))
        probs[name] = p
    return signals, ix, probs


def outcomes(b, begin, stop, signals):
    # Match original A+12 event boundary; include horizon tail for last alerts,
    # but tail events are outside the 90-day event universe.
    old = score.A, score.N
    score.A, score.N = begin, len(b)
    try:
        events = score.events(b)
        events = events[events.e < stop].copy()
        result = {}
        for name, (i, s) in signals.items():
            require(len(i) == len(s) and (i >= begin).all() and (i < stop).all()
                    and (np.diff(i) > 6).all(), f"{name}: bad signal indices/cooldown")
            alerts = score.ledger(b, i, s)
            paired = score.pairing(b, events, alerts)
            # Reuse the exact R15 bootstrap routine, whose day origin is 275.
            alerts["day"] = (alerts.i - begin) // D + 275
            paired["day"] = (paired.e - begin) // D + 275
            result[name] = (alerts, paired)
        return result
    finally:
        score.A, score.N = old


def analyze(ledgers, b, ix, probs, begin, stop):
    w = ev.weights()
    stats = {m: ev.summarize(*v) for m, v in ledgers.items()}
    with np.errstate(divide="ignore", invalid="ignore"):
        boot = {m: ev.boot(*v, w) for m, v in ledgers.items()}
    tests = []
    for metric, ref in TESTS:
        info = {"metric": metric, "baseline": ref or "zero"}
        if ref is not None and ref not in ledgers:
            tests.append({**info, "status": "unavailable_missing_frozen_baseline", "passed": None})
            continue
        delta = boot["R15"][metric] - (boot[ref][metric] if ref else 0)
        finite = delta[np.isfinite(delta)]
        lo, hi = np.quantile(finite, [.0025, .9975]) if len(finite) else (np.nan, np.nan)
        tests.append({**info, "status": "computed", "valid": len(finite),
                      "estimate": stats["R15"][metric] - (stats[ref][metric] if ref else 0),
                      "lo": lo, "hi": hi, "passed": bool(len(finite) >= 9900 and lo > 0)})
    segments, costs, direction = {}, {}, {}
    for m, (a, x) in ledgers.items():
        segments[m] = [ev.summarize(a[a.day.between(j, j + 29)],
                                   x[x.day.between(j, j + 29)]) for j in (275, 305, 335)]
        costs[m] = []
        for delay in (0, 5, 10):
            entry = b[a.i.to_numpy(dtype=int) + 1 + delay // 5, 1]
            gross = a.s.to_numpy() * (a.end.to_numpy() / entry - 1) * 10000
            for fee in (0, 2, 5, 10):
                for slippage in (0, 2, 5):
                    net = gross - (fee + slippage) * (1 + a.end.to_numpy() / entry)
                    costs[m].append(dict(wait_min=delay, fee_one_way_bp=fee,
                                         extra_slippage_one_way_bp=slippage,
                                         n=len(a), net_bp=np.mean(net) if len(net) else None))
        stats[m]["lead_mean_minutes"] = x.hitLead.mean()
        stats[m]["alert_rate_all_bars"] = len(a) / (stop-begin)
        stats[m]["alert_rate_valid_bars"] = len(a) / len(ix) if m in MODELS else None
        stats[m]["miss_reasons"] = x.reason.value_counts().to_dict()
    y = (b[ix + 12, 4] > b[ix + 2, 1]).astype(float)
    for m, p in probs.items():
        def diag(keep):
            yy, pp = y[keep], p[keep]
            return dict(n=len(yy), brier=np.mean((pp-yy)**2) if len(yy) else None,
                        auc=sim.roc_auc_score(yy, pp) if len(np.unique(yy)) == 2 else None)
        direction[m] = {"all_valid": diag(np.ones(len(ix), bool)),
                        "R15_times": diag(np.isin(ix, ledgers["R15"][0].i))}
        # Retain scalar all-valid values for straightforward comparison.
        direction[m].update(direction[m]["all_valid"])
    a = segments["R15"]
    return dict(tests=tests, summaries=stats, segments=segments, costs=costs,
                direction=direction, valid_bars=len(ix), total_bars=stop-begin,
                segment_gate=all(x["n"] >= 20 and x["acc"] >= .60 for x in a),
                r9_retention_gate=(stats["R15"]["hits"] >= .85 * stats["R9"]["hits"]
                                   if "R9" in stats and stats["R9"]["hits"] else None))


def verified_manifest(path, anchor):
    require(sha(path) == anchor, "manifest does not match externally recorded digest")
    m = json.loads(Path(path).read_text())
    require(m.get("version") == "R16-OOS" and m.get("base") == BASE, "manifest version/base")
    require(m["archive_end_ms"] == ARCHIVE_END and m["start_ms"] >= ARCHIVE_END
            and m["start_ms"] % (D * F) == 0
            and m["end_ms"] == m["start_ms"] + 90 * D * F
            and m["frozen_at_ms"] < m["start_ms"], "manifest chronology")
    require(m["environment"] == environment(), "environment mismatch")
    require(m["files"] == hashes(ROOT, (*RAW, *SOURCES, *CODE)), "frozen files changed")
    require(now_ms() >= m["end_ms"] + 12 * F, "90 days plus outcome tail not complete")
    return m


def run(manifest, anchor, future, output, legacy_artifacts=None, legacy_log=None):
    verify_archive()
    m = verified_manifest(manifest, anchor)
    future = Path(future).resolve()
    begin, stop = ((m[key] - T) // F for key in ("start_ms", "end_ms"))
    count = stop + 12 - N
    future_hash = hashes(future, (*RAW, "capture.csv"))
    locked = m["legacy_artifacts"]
    require(locked == legacy_hashes(legacy_artifacts), "legacy artifacts must match prefreeze lock")
    require(bool(locked) == bool(legacy_log), "legacy log required iff original artifacts frozen")
    legacy_log_hash = sha(legacy_log) if legacy_log else None
    out = {"status": "conditional_on_external_timestamp_and_raw_data_provenance",
           "manifest_sha256": anchor, "future_sha256": future_hash,
           "baseline_status": ("conditional_on_prospective_legacy_log_authenticity" if locked
                               else "historical_tables_preserved_no_legacy_inference_artifacts"),
           "legacy_log_sha256": legacy_log_hash,
           "exchanges": {}, "replacement_eligible": False}
    with tempfile.TemporaryDirectory() as tmp:
        p = Path(tmp)
        compiler(p)
        concatenate_inputs(future, p, count)
        with working(p, stop + 12):
            for k, name in zip(MARKETS, RAW[:2]):
                b = np.concatenate([read_bars(ROOT / name, k, T, N),
                                    read_bars(future / name, k, ARCHIVE_END, count)])
                sigma, price, full, valid = sim.factors(b, k)
                valid[begin:stop] &= capture_mask(future / "capture.csv", k, begin, stop)
                signals, ix, probs = replay(b, sigma, price, full, valid, m["models"][k], begin, stop)
                if locked:
                    signals.update(legacy_signals(legacy_log, k, begin, stop, locked))
                results = outcomes(b, begin, stop, signals)
                out["exchanges"][k] = analyze(results, b, ix, probs, begin, stop)
                # Preserve row-level reproducibility in JSON; NaN becomes null.
                out["exchanges"][k]["alerts"] = {n: a.to_dict("records") for n,(a,x) in results.items()}
                out["exchanges"][k]["events"] = {n: x.to_dict("records") for n,(a,x) in results.items()}
    require(future_hash == hashes(future, (*RAW,"capture.csv")), "future input modified during evaluation")
    require(not legacy_log or legacy_log_hash == sha(legacy_log), "legacy log modified")
    tests = [t for v in out["exchanges"].values() for t in v["tests"]]
    out["primary_counts"] = {s: sum(t["passed"] is val for t in tests)
                             for s, val in (("passed", True), ("failed", False), ("unavailable", None))}
    out["statistical_gates_met"] = (all(t["passed"] is True for t in tests) and
        all(v["segment_gate"] and v["r9_retention_gate"] for v in out["exchanges"].values()))
    write_json(output, out)


def main():
    require(__debug__, "do not run with python -O")
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest="action", required=True)
    q = sub.add_parser("freeze")
    q.add_argument("--start", required=True, help="future 00:00 UTC timestamp with offset")
    q.add_argument("--output", required=True, type=Path)
    q.add_argument("--legacy-artifacts", type=Path)
    q = sub.add_parser("evaluate")
    q.add_argument("--manifest", required=True, type=Path)
    q.add_argument("--anchor", required=True, help="externally timestamped SHA-256")
    q.add_argument("--future", required=True, type=Path)
    q.add_argument("--output", required=True, type=Path)
    q.add_argument("--legacy-artifacts", type=Path)
    q.add_argument("--legacy-log", type=Path)
    a = p.parse_args()
    if a.action == "freeze":
        freeze(a.start, a.output, a.legacy_artifacts)
    else:
        run(a.manifest, a.anchor, a.future, a.output, a.legacy_artifacts, a.legacy_log)


if __name__ == "__main__":
    main()
