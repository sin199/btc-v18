"""Reconstruct a complete RR-03 run from archived raw packets and process proofs."""
import argparse
import csv
import gzip
from hashlib import sha256
import json
from math import ceil
from pathlib import Path
import time

from sources import HERE, PLAN, PINS, module

baseline = module("audit")
require = baseline.require
checksum = baseline.checksum
utc = baseline.utc
STEP, LIMIT, VENUES = baseline.STEP, baseline.LIMIT, baseline.VENUES
SLOTS = 288
MODES = ("clean", "before_link", "after_commit")
DENIED = (401, 403, 451)


def manifest(folder):
    run = json.loads((folder / "run.json").read_bytes())
    expected = {f"lab/{name}.py" for name in ("core", "runner", "data", "collect")}
    expected.update(f"rr03-day/{name}" for name in ("observe.py", "sources.py", "plan.md"))
    require(set(run["sources"]) == expected and run["plan"] == PLAN, "wrong source set or plan")
    for name, h in run["sources"].items():
        require(sha256((HERE.parent / name).read_bytes()).hexdigest() == h, f"changed file {name}")
    require(run["dependencies"] == {k: v[2] for k, v in PINS.items()}, "dependency mismatch")
    first = ceil((run["created_ms"] + 30_000) / STEP) * STEP
    require(run["start_ms"] == first and run["end_ms"] == first + SLOTS * STEP, "clock grid")
    state = {}
    for k in VENUES:
        probe = json.loads((folder / f"preflight-{k}.json").read_bytes())
        require(checksum(probe) == run["probes"][k], "preflight integrity")
        baseline.check_packet(probe, k, "clock", probe["sent_ms"], 0, run["created_ms"])
        state[k] = dict(blocked=probe["http"] in DENIED, hold=probe.get("retry_ms", 0),
                        preflight=probe["http"])
    return run, state


def observations(folder, start):
    for hour in range(24):
        with gzip.open(folder / f"h{hour:02d}.jsonl.gz", "rt", encoding="utf-8") as source:
            lines = list(source)
        require(len(lines) == 12, "incomplete block")
        for n, line in enumerate(lines, 1):
            slot = json.loads(line)
            require(slot["close_ms"] == start + STEP * (hour * 12 + n), "wrong row or duplicate")
            require(set(slot["files"]) == set(VENUES), "venue grid")
            yield slot["close_ms"], slot["files"]


def inspect_market(close, k, evidence, state, requests):
    snapshot = evidence.get("snapshot.json")
    bar, selected, attempts = None, None, []
    reasons = []
    if state["blocked"]:
        require(not evidence, "continued after access refusal")
    files = [name for name in evidence if name.startswith("request-")]
    for offset in baseline.INTERVALS:
        path = f"request-{offset}.json"
        if path not in files:
            continue
        require(not state["blocked"] and bar is None and close + offset >= state["hold"], "unexpected poll")
        attempt = evidence[path]
        packets = attempt["packets"]
        require(attempt["offset_ms"] == offset and set(packets) == set(baseline.ENDPOINTS[k][1]),
                "incorrect batch")
        for name, part in packets.items():
            limit = snapshot["created_ms"] if snapshot else close + STEP
            info = baseline.check_packet(part, k, name, close, offset, limit)
            requests.append(info)
            state["blocked"] |= part["http"] in DENIED
            state["hold"] = max(state["hold"], part.get("retry_ms", 0))
        bar = baseline.decode(k, close, packets)
        attempts.append((offset, checksum(attempt)))
        if bar is not None:
            selected = offset
    require(len(files) == len(attempts), "unregistered poll")
    if snapshot:
        require((snapshot["venue"], snapshot["close_ms"]) == (k, close), "incorrect snapshot identity")
        require([(a["offset_ms"], a["sha256"]) for a in snapshot["attempts"]] == attempts, "input hashes")
        require(snapshot["bar"] == bar and snapshot["status"] == ("ready" if bar else "missing"),
                "reconstructed prices disagree")
        reasons = [a["reason"] for a in snapshot["attempts"]]
    if state["blocked"]:
        status = "restricted"
    elif bar:
        status = "ready"
    elif not attempts:
        status = "unobserved"
    elif any(p["received_ms"] > close + LIMIT for name in files for p in evidence[name]["packets"].values()):
        status = "late"
    elif "incomplete closed bar" in reasons:
        status = "unconfirmed"
    else:
        status = "missing"
    return dict(close_utc=utc(close), venue=k, status=status, polls=len(attempts), selected_offset_ms=selected,
                arrival_ms=bar["available_ms"] - close if bar else None, reasons=" | ".join(reasons))


def receipt_result(close, k, evidence, mode):
    def event(step):
        return evidence[f"{mode}-{step}.json"]

    row = dict(close_utc=utc(close), venue=k, mode=mode, valid=False, status=None,
               publication_ms=None, spare_ms=None, recovery_ms=None, staged=None, reason=None)
    if "snapshot.json" not in evidence:
        row["reason"] = "no snapshot"
        return row
    snapshot = evidence["snapshot.json"]
    try:
        names = {name.split("/", 1)[1] for name in evidence if name.startswith(mode + "/")}
        require({n for n in names if not n.startswith(".rr-01-")} == {"proof.json", "receipt.json"},
                "formal files")
        staged = [n for n in names if n.startswith(".rr-01-")]
        row["staged"] = len(staged)
        require(len(staged) == int(mode == "before_link"), "unexpected temporary file count")
        doc = evidence[f"{mode}/receipt.json"]
        proof = evidence[f"{mode}/proof.json"]
        row["status"] = doc["status"]
        for obj in [doc, *(evidence[f"{mode}/{n}"] for n in staged)]:
            require(obj["snapshot_sha"] == checksum(snapshot) and obj["status"] == snapshot["status"]
                    and obj["kind"] == "RR-03-shadow" and obj["venue"] == k and obj["close_ms"] == close,
                    "incorrect input binding")
        hashes = {"receipt.json": checksum(doc), "proof.json": checksum(proof)}
        require(proof["sha256"] == hashes["receipt.json"], "publication proof")
        first = event(mode)
        require(first["exit"] == {"clean": 0, "before_link": 61, "after_commit": 62}[mode], "wrong exit")
        require(first["files"] == ({} if mode == "before_link" else hashes), "wrong first files")
        require(close <= snapshot["created_ms"] <= first["start_ms"] <= first["end_ms"], "initial chronology")
        previous = first["end_ms"]
        for step in (["repeat"] if mode == "clean" else ["recover", "repeat"]):
            action = event(step)
            require(action["exit"] == 0 and action["files"] == hashes, "repeat or recovery mismatch")
            require(previous <= action["start_ms"] <= action["end_ms"], "retry chronology")
            previous = action["end_ms"]
        published = event("recover") if mode == "before_link" else first
        done = proof["completed_ms"]
        require(published["start_ms"] <= doc["asof_ms"] <= doc["recorded_ms"] <= done <= published["end_ms"],
                "publication chronology")
        row.update(publication_ms=done - close, spare_ms=close + LIMIT - done)
        if mode != "clean":
            row["recovery_ms"] = event("recover")["end_ms"] - first["end_ms"]
            require(event("recover")["end_ms"] <= close + LIMIT, "late recovery")
        require(done <= close + LIMIT, "late publication")
        row["valid"] = True
    except (ValueError, KeyError, TypeError) as exc:
        row["reason"] = str(exc)
    return row


def distribution(values):
    series = sorted(values)
    return dict(n=len(series), **{label: series[ceil(len(series) * p / 100) - 1] if series else None
                                 for label, p in (("p50", 50), ("p95", 95), ("p99", 99), ("max", 100))})


def summary(k, state, markets, receipts, late_ok):
    slots = [r for r in markets if r["venue"] == k]
    paths = [r for r in receipts if r["venue"] == k and r["valid"]]
    lags = [r["arrival_ms"] for r in slots if r["status"] == "ready"]
    gap = longest = 0
    for r in slots:
        gap = 0 if r["status"] == "ready" else gap + 1
        longest = max(longest, gap)
    passed = len(lags) == SLOTS and len(paths) == 3 * SLOTS and late_ok
    return dict(verdict="RESTRICTED" if state["blocked"] else ("PASS" if passed else "FAIL"),
                preflight_http=state["preflight"], expected=SLOTS, timely=len(lags), coverage=len(lags) / SLOTS,
                first_poll_ready=sum(r["selected_offset_ms"] == 1_000 for r in slots),
                longest_gap=longest, arrival_ms=distribution(lags), valid_receipts=len(paths),
                ready_receipts=sum(r["status"] == "ready" for r in paths), late_rejected=late_ok,
                min_spare_ms=min((r["spare_ms"] for r in paths), default=None),
                recovery_ms={m: distribution(r["recovery_ms"] for r in paths if r["mode"] == m)
                             for m in MODES if m != "clean"})


def review(folder):
    run, states = manifest(folder)
    end = json.loads((folder / "finished.json").read_bytes())
    require(end["manifest_sha"] == checksum(run) and
            run["end_ms"] + LIMIT < end["finished_ms"] <= time.time_ns() // 1_000_000, "window incomplete")
    requests, markets, receipts = [], [], []
    paired, latencies = 0, []
    first_poll = {}
    for close, by_venue in observations(folder, run["start_ms"]):
        for k, files in by_venue.items():
            if "request-1000.json" in files:
                first_poll.setdefault(k, close)
            markets.append(inspect_market(close, k, files, states[k], requests))
            if files:
                receipts.extend(receipt_result(close, k, files, mode) for mode in MODES)
        if all(row["status"] == "ready" for row in markets[-2:]):
            paired += 1
            latencies.append(max(row["arrival_ms"] for row in markets[-2:]))
    results = {}
    for k in VENUES:
        path = folder / f"late-{k}.json"
        late_ok = None
        if path.exists():
            control = json.loads(path.read_bytes())
            event = control["event"]
            late_ok = (control["close_ms"] == first_poll.get(k) and event["exit"] == 63 and
                       event["start_ms"] > control["close_ms"] + LIMIT and not event["files"])
        results[k] = summary(k, states[k], markets, receipts, late_ok)
    passed = paired == SLOTS and all(r["verdict"] == "PASS" for r in results.values())
    verdict = dict(start=utc(run["start_ms"]), end=utc(run["end_ms"]), venues=results, paired=paired,
                   pair_arrival_ms=distribution(latencies), dual_verdict="PASS" if passed else "FAIL")
    return {"markets": markets, "requests": requests, "receipts": receipts}, verdict


def export(evidence, output):
    tables, verdict = review(evidence)
    output.mkdir(parents=True, exist_ok=False)
    for name, rows in tables.items():
        with (output / f"{name}.csv").open("x", newline="", encoding="utf-8") as stream:
            if rows:
                writer = csv.DictWriter(stream, list(rows[0]), lineterminator="\n")
                writer.writeheader()
                writer.writerows(rows)
    report = json.dumps(verdict, indent=2) + "\n"
    (output / "verdict.json").write_text(report, encoding="utf-8")
    print(report, end="")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("evidence", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    export(args.evidence, args.output)
