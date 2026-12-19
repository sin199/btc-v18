"""Supplementary RR-03 file evidence diagnosis. This does not determine acceptance."""
import argparse
from collections import Counter
from datetime import datetime, timezone
import gzip
from hashlib import sha256
import json
from pathlib import Path
import time


def digest(data):
    return sha256((json.dumps(data, sort_keys=True, ensure_ascii=False, allow_nan=False,
                              separators=(",", ":")) + "\n").encode()).hexdigest()


def report(root):
    run = json.loads((root/"run.json").read_bytes())
    finish = json.loads((root/"finished.json").read_bytes())
    if not (finish["manifest_sha"] == digest(run)
            and run["end_ms"]+60000 < finish["finished_ms"] <= time.time_ns()//1000000):
        raise ValueError("unfinished window")
    checks = {mode: Counter() for mode in ("clean", "before_link", "after_commit")}
    polls = Counter()
    anomalies = []
    count = 0
    for h in range(24):
        with gzip.open(root/f"h{h:02d}.jsonl.gz", "rt") as stream:
            for line in stream:
                count += 1
                row = json.loads(line)
                close = row["close_ms"]
                if close != run["start_ms"]+count*300000 or row["files"]["bn"]:
                    raise ValueError("unexpected grid or activity on a restricted venue")
                folder = row["files"]["okx"]
                snap = folder.get("snapshot.json")
                if not snap or not snap.get("bar"):
                    polls["no_bar"] += 1
                    continue
                packet = folder[f"request-{snap['attempts'][-1]['offset_ms']}.json"]["packets"]
                received = max(r["received_ms"] for r in packet.values())
                if received != snap["bar"]["available_ms"] or digest(packet) != snap["bar"]["source_sha"]:
                    raise ValueError("batch binding mismatch")
                polls[str(snap["attempts"][-1]["offset_ms"])] += 1
                for mode, expected in (("clean", 0), ("before_link", 61), ("after_commit", 62)):
                    stat = checks[mode]
                    f = folder.get(mode+"/receipt.json")
                    proof = folder.get(mode+"/proof.json")
                    first = folder.get(f"{mode}-{mode}.json", {})
                    recovery = folder.get(f"{mode}-recover.json", {})
                    repeat = folder.get(f"{mode}-repeat.json", {})
                    stat["attempted"] += 1
                    if not (f and proof):
                        stat["absent"] += 1
                        continue
                    hashes = {"receipt.json": digest(f), "proof.json": digest(proof)}
                    done = proof["completed_ms"]
                    bound = (proof["sha256"] == hashes["receipt.json"]
                             and f["snapshot_sha"] == digest(snap)
                             and f["close_ms"] == close and f["venue"] == "okx"
                             and f["status"] == snap["status"] == "ready")
                    on_time = (bound and received <= snap["created_ms"] <= f["asof_ms"]
                               <= f["recorded_ms"] <= done <= close+60000)
                    same = repeat.get("files") == hashes and repeat.get("exit") == 0
                    stat["bound_on_time"] += int(on_time)
                    stat["unchanged_on_repeat"] += int(same)
                    stat["first_exit_as_expected"] += int(first.get("exit") == expected)
                    if mode != "clean":
                        stat["recovery_files_on_time"] += int(
                            recovery.get("exit") == 0 and recovery.get("files") == hashes
                            and recovery.get("end_ms", close+60001) <= close+60000)
                    if first.get("exit") != expected or not (on_time and same):
                        anomalies.append(dict(close_utc=datetime.fromtimestamp(close/1000, timezone.utc).isoformat(),
                            mode=mode, expected_exit=expected, first=first, recovery=recovery,
                            repeat=repeat, receipt_sha256=digest(f), on_time=on_time,
                            confirmed_at_ms=done-close, repeated_unchanged=same))
    if count != 288:
        raise ValueError("incomplete input")
    return dict(okx_selected_offset_ms=polls, okx_file_checks=checks, anomalies=anomalies)


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("root", type=Path)
    print(json.dumps(report(ap.parse_args().root), indent=2, sort_keys=True))
