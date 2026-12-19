"""Finite RR-03 shadow run. A single controller can resume the original clock grid."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import fcntl
import multiprocessing
import os
from pathlib import Path
import traceback

from sources import HERE, LAB, PLAN, PINS, module

market = module("market")
rr01 = module("prototype")
from core import DAY, F, VENUES, canonical, digest, need, now, read, sha

DEADLINE = market.DEADLINE
MODES = ("clean", "before_link", "after_commit")
DENIED = (401, 403, 451)


def save(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    rr01.publish(path, obj, lambda: None)


def writer(folder, snapshot, mode):
    close = snapshot["close_ms"]
    with (folder / "writer.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        at = now()
        if at > close + DEADLINE:
            os._exit(63)
        rr01.check_time(close - F, at, close)
        dest = folder / "receipt.json"
        key = digest(canonical(snapshot))
        if dest.exists():
            need(read(dest)["snapshot_sha"] == key, "unexpected receipt")
            return
        doc = dict(kind="RR-03-shadow", snapshot_sha=key, venue=snapshot["venue"],
                   close_ms=close, status=snapshot["status"], asof_ms=at, recorded_ms=now())

        def gate():
            rr01.check_time(close - F, now(), doc["recorded_ms"])
            if mode == "before_link":
                os._exit(61)

        rr01.publish(dest, doc, gate)
        save(folder / "proof.json", dict(completed_ms=now(), sha256=sha(dest)))
        if mode == "after_commit":
            os._exit(62)


def execute(folder, snapshot, mode):
    start = now()
    child = multiprocessing.get_context("spawn").Process(target=writer, args=(folder, snapshot, mode))
    child.start()
    child.join(timeout=8)
    if child.is_alive():
        child.kill()
        child.join()
    return dict(start_ms=start, end_ms=now(), exit=child.exitcode,
                files={f.name: sha(f) for f in folder.glob("*.json")},
                staged=len(list(folder.glob(".rr-01-*"))))


def test_path(folder, snapshot, mode):
    dest = folder / mode
    dest.mkdir()
    steps = [mode]
    if mode != "clean":
        steps.append("recover")
    steps.append("repeat")
    for step in steps:
        event = execute(dest, snapshot, step)
        save(folder / f"{mode}-{step}.json", event)


def apply_status(packets, state):
    for p in packets:
        if p["http"] in DENIED:
            state["denied"] = p["http"]
        state["hold_ms"] = max(state["hold_ms"], p.get("retry_ms", 0))


def observe_slot(folder, close, venue, state):
    folder.mkdir(parents=True, exist_ok=True)
    selected = None
    attempts = []
    for offset in market.OFFSETS:
        path = folder / f"request-{offset}.json"
        if path.exists():
            attempt = read(path)
        else:
            if state["denied"] or state["hold_ms"] > close + offset:
                continue
            market.wait_until(close + offset)
            if now() > close + offset + 1_000:
                continue
            with ThreadPoolExecutor(max_workers=4) as pool:
                jobs = {key: pool.submit(market.get, url) for key, url in market.urls(venue, close).items()}
                batch = {key: job.result() for key, job in jobs.items()}
            attempt = dict(offset_ms=offset, packets=batch)
            save(path, attempt)
        batch = attempt["packets"]
        apply_status(batch.values(), state)
        selected, reason = market.accept(venue, close, batch)
        attempts.append(dict(offset_ms=offset, reason=reason, sha256=sha(path)))
        if selected or state["denied"]:
            break
    snap = dict(close_ms=close, venue=venue, created_ms=now(), attempts=attempts,
                status="ready" if selected else "missing", bar=selected)
    save(folder / "snapshot.json", snap)
    if now() <= close + DEADLINE:
        with ThreadPoolExecutor(max_workers=3) as pool:
            work = [pool.submit(test_path, folder, snap, mode) for mode in MODES]
            for job in work:
                job.result()
    print(close, venue, snap["status"], attempts[-1]["reason"] if attempts else "no poll", flush=True)


def run_slot(base, close, venue, state):
    if state["denied"]:
        return
    folder = base / str(close) / venue
    try:
        if (folder / "snapshot.json").exists() or now() > close + DEADLINE:
            for path in folder.glob("request-*.json"):
                apply_status(read(path)["packets"].values(), state)
            return
        observe_slot(folder, close, venue, state)
        if not (base / f"late-{venue}.json").exists() and (folder / "request-1000.json").exists():
            market.wait_until(close + DEADLINE + 200)
            late = folder / "late"
            late.mkdir(exist_ok=True)
            event = execute(late, read(folder / "snapshot.json"), "late")
            save(base / f"late-{venue}.json", dict(close_ms=close, event=event))
    except Exception as exc:
        traceback.print_exc()
        save(folder / f"error-{now()}.json", dict(time_ms=now(), error=type(exc).__name__))


def identity():
    files = [HERE / n for n in ("observe.py", "sources.py", "plan.md")]
    files.extend(LAB / n for n in ("core.py", "runner.py", "data.py", "collect.py"))
    return dict(plan=PLAN, sources={str(p.relative_to(HERE.parent)): sha(p) for p in files},
                dependencies={k: v[2] for k, v in PINS.items()})


def initialize(base):
    path = base / "run.json"
    if not path.exists():
        for venue in VENUES:
            dest = base / f"preflight-{venue}.json"
            if not dest.exists():
                save(dest, market.get(market.urls(venue, 0)["clock"]))
        stamp = now()
        start = ((stamp + 30_000 + F - 1) // F) * F
        save(path, dict(**identity(), created_ms=stamp, start_ms=start, end_ms=start + DAY,
                        probes={k: sha(base / f"preflight-{k}.json") for k in VENUES}))
    manifest = read(path)
    need(all(manifest[k] == v for k, v in identity().items()), "frozen code mismatch")
    states = {}
    for venue in VENUES:
        dest = base / f"preflight-{venue}.json"
        need(sha(dest) == manifest["probes"][venue], "preflight hash mismatch")
        states[venue] = dict(denied=None, hold_ms=0)
        apply_status([read(dest)], states[venue])
    print("RR-03", manifest["start_ms"], manifest["end_ms"], states, flush=True)
    return manifest, states


def run(base):
    base.mkdir(parents=True, exist_ok=True)
    with (base / "controller.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        manifest, states = initialize(base)
        if (base / "finished.json").exists():
            return
        with ThreadPoolExecutor(max_workers=2) as pool:
            for close in range(manifest["start_ms"] + F, manifest["end_ms"] + 1, F):
                market.wait_until(close)
                jobs = [pool.submit(run_slot, base, close, k, states[k]) for k in VENUES]
                for job in jobs:
                    job.result()
        market.wait_until(manifest["end_ms"] + DEADLINE + 1)
        save(base / "finished.json", dict(finished_ms=now(), manifest_sha=sha(base / "run.json")))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("base", type=Path)
    run(parser.parse_args().base.resolve())
