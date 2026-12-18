"""Run the frozen RR-01 matrix against real Lab code with synthetic inputs."""
import argparse
import csv
import json
import multiprocessing
import os
from pathlib import Path
import signal
import tempfile
from unittest.mock import patch

import prototype
from core import ARCHIVE_END, DAY, F, VENUES, canonical, digest, jsonl
from data import snapshot
from evaluate import evaluate
from registry import register
import runner

START = ARCHIVE_END + 4 * DAY
CLOSE = START + F
CASES = ("clean", "after_first", "partial_second", "deadline", "expired", "future_snapshot")
ARRIVAL = {"deadline": 60_000, "expired": 60_001}
MODEL = """import json
import sys
for line in sys.stdin:
    q = json.loads(line)
    current = q['history'][q['venue']][-1]
    print(json.dumps({'side': 1 if current['c'] > current['o'] else -1, 'status': 'ready'}), flush=True)
"""


class Clock:
    def __init__(self, value):
        self.value = value

    def __call__(self):
        return self.value


def fixture(folder, venues):
    package = folder / "model"
    package.mkdir(parents=True)
    (package / "model.py").write_text(MODEL, encoding="utf-8")
    spec = dict(experiment_id="rr-01", participant="research", model_id="synthetic-direction",
                mode="prospective", start=START, end=START + DAY, venues=list(venues), lookback=2,
                cooldown=6, command=["python", "model.py"], hypothesis="synthetic clock only",
                training_last_label_ms=START - 1, training_sources=["synthetic; no fit"],
                valid_until=START + DAY)
    root = register(folder / "lab", spec, package, clock=lambda: START - 1)
    rows = []
    for index in range(2):
        for venue in VENUES:
            t = START + index * F
            c = 101.0 if venue == "bn" else 99.0
            rows.append(dict(venue=venue, t=t, o=100.0, h=max(100.0, c), l=min(100.0, c),
                             c=c, v=1.0, q=c, index=c, mark=c, available_ms=t + F,
                             kind="observed", source_sha="a" * 64))
    snapshot(folder / "slot", rows[:2])
    snapshot(folder / "next", rows)
    snapshot(folder / "future", [dict(row, available_ms=CLOSE + 2_001) for row in rows[:2]])
    return root


def captures(root):
    valid, invalid = {}, []
    for p in sorted((root / "sealed").glob("*.json")):
        raw = p.read_bytes()
        try:
            receipt = json.loads(raw)
        except (ValueError, UnicodeError):
            invalid.append(p.name)
        else:
            valid[receipt["venue"]] = raw
    return valid, invalid


def attempt(record, *args):
    try:
        record(*args)
    except Exception as exc:
        return type(exc).__name__ + ": " + str(exc)
    return "OK"


def apply_fault(version, mode, venue, record, root, dataset, clock):
    if mode == "clean":
        return attempt(record, root, dataset, clock)
    if version == "original":
        real_put = runner.put

        def put(path, body):
            if mode == "partial_second" and body["venue"] != venue:
                with path.open("xb") as stream:
                    stream.write(canonical(body)[:16])
                raise OSError("injected write interruption")
            real_put(path, body)
            if mode != "partial_second" and body["venue"] == venue:
                raise OSError("injected lost acknowledgment")
        with patch.object(runner, "put", put):
            return attempt(record, root, dataset, clock)
    real_publish = prototype.publish

    def publish(path, body, before_link):
        if mode == "partial_second" and body["venue"] != venue:
            def interrupted(_fd):
                raise OSError("injected write interruption")
            with (patch.object(prototype.os, "fsync", side_effect=interrupted),
                  patch.object(prototype, "canonical", lambda receipt: canonical(receipt)[:16])):
                real_publish(path, body, before_link)
        else:
            real_publish(path, body, before_link)
            if mode != "partial_second" and body["venue"] == venue:
                raise OSError("injected lost acknowledgment")
    with patch.object(prototype, "publish", publish):
        return attempt(record, root, dataset, clock)


def matrix(output):
    rows = []
    for version, record in (("original", runner.record), ("prototype", prototype.record)):
        for venues in (VENUES, VENUES[::-1]):
            for case in CASES:
                folder = output / f"{version}-{venues[0]}-{case}"
                root = fixture(folder, venues)
                clock = Clock(CLOSE + 1_000)
                first = apply_fault(version, case, venues[0], record, root, folder / "slot", clock)
                before, unreadable_before = captures(root)
                clock.value = CLOSE + ARRIVAL.get(case, 2_000)
                dataset = folder / ("future" if case == "future_snapshot" else "slot")
                retry = attempt(record, root, dataset, clock)
                after, unreadable_after = captures(root)
                sealed = attempt(runner.seal, root, folder / "final.jsonl", Clock(START + DAY))
                final_count = len(jsonl(folder / "final.jsonl")) if sealed == "OK" else None
                rows.append(dict(version=version, first_venue=venues[0], case=case, first=first,
                    retry=retry, valid_before=len(before), bad_before=len(unreadable_before),
                    valid_after=len(after), bad_after=len(unreadable_after),
                    unchanged=all(after.get(k) == v for k, v in before.items()),
                    seal_ok=sealed == "OK", final_count=final_count,
                    first_sha_before=digest(before[venues[0]]), first_sha_after=digest(after[venues[0]]),
                    second_recorded_ms=(json.loads(after[venues[1]])["recorded_ms"] - CLOSE
                                        if venues[1] in after else None)))
    return rows


def child(root, dataset, start, terminate):
    start.wait()
    if terminate:
        def kill(_fd):
            os.kill(os.getpid(), signal.SIGKILL)
        with patch.object(prototype.os, "fsync", kill):
            prototype.record(root, dataset, Clock(CLOSE + 1_000))
    else:
        prototype.record(root, dataset, Clock(CLOSE + 1_000))


def child_checks(output):
    context = multiprocessing.get_context("fork")
    results = {}
    for name, count in (("competing_processes", 2), ("killed_before_publish", 1)):
        folder = output / name
        root = fixture(folder, VENUES)
        start = context.Event()
        killed = name == "killed_before_publish"
        workers = [context.Process(target=child, args=(root, folder / "slot", start, killed))
                   for _ in range(count)]
        for worker in workers:
            worker.start()
        start.set()
        for worker in workers:
            worker.join(timeout=20)
            if worker.is_alive():
                worker.kill()
                worker.join()
                raise RuntimeError("child failed to exit")
        valid, invalid = captures(root)
        if killed:
            assert workers[0].exitcode == -signal.SIGKILL
            assert not valid and not invalid
            assert list((root / "sealed").glob(".rr-01-*")), "kill missed staged write"
            assert prototype.record(root, folder / "slot", Clock(CLOSE + 2_000)) == 2
            valid, invalid = captures(root)
        else:
            assert all(p.exitcode == 0 for p in workers)
        assert len(valid) == 2 and not invalid
        results[name] = "PASS"
    return results


def clock_checks(output):
    results = {}
    for name, finish in (("publish_past_deadline", CLOSE + 60_001),
                         ("clock_rollback", CLOSE + 999)):
        folder = output / name
        root = fixture(folder, VENUES)
        phase_clock = iter((CLOSE + 1_000, CLOSE + 1_000,
                            finish if name == "clock_rollback" else CLOSE + 1_000, finish))
        state = attempt(prototype.record, root, folder / "slot", lambda: next(phase_clock))
        assert state.startswith("ValueError: outside current seal window") and captures(root) == ({}, [])
        results[name] = "PASS"
    folder = output / "wait_past_slot"
    root = fixture(folder, VENUES)
    phase_clock = iter((CLOSE + 1_000, CLOSE + F + 1_000))
    state = attempt(prototype.record, root, folder / "next", lambda: next(phase_clock))
    assert state.startswith("ValueError: outside current seal window") and captures(root) == ({}, [])
    results["wait_past_slot"] = "PASS"
    return results


def compatibility_check(output):
    folder = output / "consumer"
    root = fixture(folder, VENUES)
    # Use only the first actual market's row at the first asof. It gets a direction;
    # the other market resolves as missing. Both sealed rows are final.
    one = next(x for x in jsonl(folder / "slot" / "bars.jsonl") if x["venue"] == "bn")
    snapshot(folder / "one", [one])
    prototype.record(root, folder / "one", Clock(CLOSE + 1_000))
    assert prototype.record(root, folder / "slot", Clock(CLOSE + 2_000)) == 0
    updated = jsonl(folder / "next" / "bars.jsonl")
    for bar in updated:
        if bar["t"] == START and bar["venue"] == "okx":
            bar["available_ms"] = CLOSE + 1_500
    snapshot(folder / "later", updated)
    prototype.record(root, folder / "later", Clock(CLOSE + F + 1_000))
    dest = folder / "sealed.jsonl"
    finished = Clock(START + DAY)
    runner.seal(root, dest, finished)
    rows = {(r["venue"], r["t"]): r for r in jsonl(dest)}
    assert rows["okx", START]["status"] == "missing"
    assert rows["bn", START + F]["cooldown"] and rows["bn", START + F]["side"] == 0
    assert rows["okx", START + F]["side"] == -1 and not rows["okx", START + F]["cooldown"]
    evaluate(root, folder / "later", dest, folder / "evaluated.json", finished)
    return {"sealed_evaluation_and_cooldown": "PASS"}


def export(output, filename, rows):
    with (output / filename).open("x", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, list(rows[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix=".rr-01-", dir=args.output.resolve().parent) as scratch:
        scratch = Path(scratch)
        rows = matrix(scratch)
        checks = child_checks(scratch) | clock_checks(scratch) | compatibility_check(scratch)
    args.output.mkdir(parents=True, exist_ok=False)
    export(args.output, "matrix.csv", rows)
    export(args.output, "checks.csv", [dict(check=k, result=v) for k, v in checks.items()])
    print(f"Recorded {len(rows)} scenarios and {len(checks)} supplemental checks")


if __name__ == "__main__":
    main()
