"""Validate frozen evidence and regenerate actions. No market access."""
import gzip
import json
from pathlib import Path
import time

from model import (DAY, DEADLINE, F, FIN, RUN_SHA, SPLITS, STEP, WARM, canonical,
                   decide, digest, from_snapshot, identity, need, state, update)
from observe import bound_inputs


def load_forward(root, hours=24):
    need(1 <= hours <= 24, "bad hour count")
    need(digest((root/"run.json").read_bytes()) == RUN_SHA, "run hash")
    data = (root/"manifest.json").read_bytes()
    manifest = json.loads(data)
    need(manifest["created_ms"] < F and all(manifest[k] == v for k, v in identity().items()),
         "frozen code or window mismatch")
    key = digest(data)
    if hours == 24:
        need(time.time_ns()//1_000_000 > FIN+DEADLINE, "evaluation too early")
        final = json.loads((root/"finished.json").read_bytes())
        need(final["manifest_sha"] == RUN_SHA and final["finished_ms"] >= FIN+DEADLINE, "premature completion")
    bars, calls, arrivals, raw, issues = {}, {}, {}, [], []
    prev = state()
    for hour in range(hours):
        path = root/f"h{hour:02d}.jsonl.gz"
        with gzip.open(path, "rb") as stream:
            lines = list(stream)
        need(len(lines) == 12, "hour incomplete")
        for j, line in enumerate(lines):
            t = WARM+(hour*12+j)*STEP
            obj = json.loads(line)
            need(obj["t"] == t and canonical(obj) == line, "bad archive grid")
            snap = obj["snapshot"]
            raw.append(canonical(snap) if snap else None)
            row = from_snapshot(snap, t) if snap else None
            if row:
                bars[t] = row
            else:
                issues.append(dict(t=t, reason="missing_market"))
            doc, proof, ack = obj["decision"], obj["proof"], obj["ack"]
            if not F <= t < FIN-12*STEP:
                need(doc is None and proof is None and ack is None, "out-of-window action")
                continue
            timely = False
            if doc and proof and ack:
                need(digest(canonical(doc)) == proof["sha256"] and
                     digest(canonical(proof)) == ack["proof_sha"], "receipt altered")
                arrived = ack["proof_synced_ms"]
                timely = t+STEP <= doc["recorded_ms"] <= proof["completed_ms"] <= arrived <= t+STEP+DEADLINE
            if timely:
                need(doc["manifest"] == key and doc["inputs"] == bound_inputs(raw[-76:]),
                     "different lookback")
                if snap:
                    need(snap["created_ms"] <= doc["recorded_ms"], "future snapshot")
                prediction = decide(t, [bars.get(u) for u in range(t-75*STEP, t+1, STEP)], prev)
                need(canonical(prediction) == canonical(doc["prediction"]), f"replay conflict {t}")
                calls[t] = prediction
                arrivals[t] = arrived
                prev = update(prev, prediction)
            else:
                issues.append(dict(t=t, reason="missing_or_late_decision"))
                prev = update(prev, None)
    complete = root/"complete.json"
    if hours == 24:
        if complete.exists():
            marker = json.loads(complete.read_bytes())
            need(marker["manifest"] == key and marker["ended_ms"] >= FIN-12*STEP, "early marker")
        else:
            issues.append(dict(t=FIN, reason="absent_end_marker"))
    return bars, calls, arrivals, issues


def historical(bars, part):
    start, end = SPLITS[part]
    current = state()
    window = [bars.get(t) for t in range(start-75*STEP, start, STEP)]
    calls, arrivals = {}, {}
    for t in range(start, end-12*STEP, STEP):
        window.append(bars.get(t))
        pred = decide(t, window, current)
        calls[t] = pred
        arrivals[t] = t+STEP+15000
        current = update(current, pred)
        window.pop(0)
    issues = [dict(t=t, reason="invalid_market") for t in range(start-DAY*STEP, end, STEP)
              if t not in bars]
    return calls, arrivals, issues


if __name__ == "__main__":
    import sys
    hours = int(sys.argv[2])
    grid, decisions, receipts, problems = load_forward(Path(sys.argv[1]), hours)
    print(f"checked {hours} hours, {len(grid)} inputs, {len(decisions)} decisions, {len(problems)} gaps")

