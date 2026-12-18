"""Run one finite RR-02 shadow pilot. Only this entry point contacts the markets."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import fcntl
import importlib.util
import os
from pathlib import Path
import subprocess
import sys

from market import DEADLINE, observe, wait_until
from core import F, VENUES, need, now, put, read, sha

HERE = Path(__file__).resolve().parent
RR01 = "ea89f497aa5425110ee7dbbba5403d62f9a3c082c55512ee0e5f1c324155abc3"
PLAN = "9e2fed865d77f1983af8eddca19b08b18d46a71b"
PATHS = ("clean", "after_first", "before_second")


def load_rr01(path):
    need(sha(path) == RR01, "RR-01 source mismatch")
    spec = importlib.util.spec_from_file_location("rr01", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def writer(rr01, folder, mode):
    snapshot = read(folder.parent / "snapshot.json")
    close = snapshot["close_ms"]
    with (folder / "writer.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        at = now()
        if at > close + DEADLINE:
            return 63
        rr01.check_time(close - F, at, close)
        for pos, k in enumerate(snapshot["order"]):
            path = folder / f"{k}.json"
            data = snapshot["markets"][k]
            if path.exists():
                old = read(path)
                need(old["venue"] == k and old["close_ms"] == close and old["input"] == data,
                     "conflicting published content")
                continue
            receipt = dict(kind="RR-02-shadow", venue=k, close_ms=close, input=data,
                           asof_ms=at, recorded_ms=now())

            def before_link():
                rr01.check_time(close - F, now(), receipt["recorded_ms"])
                if mode == "before_second" and pos == 1:
                    os._exit(62)

            rr01.publish(path, receipt, before_link)
            # Observe completion after link and directory fsync, before any injected exit.
            completed = now()
            put(folder / f"{k}.proof", dict(completed_ms=completed, sha256=sha(path)))
            if mode == "after_first" and pos == 0:
                os._exit(61)
    return 0


def state(folder):
    return {p.name: sha(p) for p in sorted(folder.glob("*.json"))}


def invoke(source, folder, mode):
    started = now()
    completed = subprocess.run([sys.executable, "-B", str(HERE / "observe.py"), str(source),
                                str(folder), "--writer", mode])
    return dict(start_ms=started, end_ms=now(), exit=completed.returncode,
                files=state(folder), staged=len(list(folder.glob(".rr-01-*"))))


def run_path(source, root, mode):
    folder = root / mode
    folder.mkdir()
    events = [invoke(source, folder, mode)]
    if mode != "clean":
        events.append(invoke(source, folder, "recover"))
    events.append(invoke(source, folder, "repeat"))
    put(root / f"{mode}.log.json", events)
    print(root.name, mode, [x["exit"] for x in events], flush=True)


def run(source, output):
    output.mkdir(parents=True)
    start = now()
    first = ((start + 15_000 + F - 1) // F) * F
    targets = [first + i * F for i in range(3)]
    put(output / "run.json", dict(plan=PLAN, rr01=RR01, started_ms=start, targets=targets,
                                  sources={n: sha(HERE / n) for n in ("market.py", "observe.py", "plan.md")}))
    print("RR-02 targets", targets, flush=True)
    hold = dict.fromkeys(VENUES, 0)
    for i, close in enumerate(targets):
        folder = output / str(close)
        folder.mkdir()
        markets = observe(folder, close, hold)
        order = VENUES if i % 2 == 0 else VENUES[::-1]
        put(folder / "snapshot.json", dict(close_ms=close, order=order, markets=markets, created_ms=now()))
        with ThreadPoolExecutor(max_workers=3) as pool:
            list(pool.map(lambda mode: run_path(source, folder, mode), PATHS))
        if i == 0:
            wait_until(close + DEADLINE + 200)
            late = folder / "expired"
            late.mkdir()
            put(folder / "expired.log.json", invoke(source, late, "expired"))
            print("late control completed", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("rr01_source", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--writer", choices=(*PATHS, "recover", "repeat", "expired"))
    args = parser.parse_args()
    rr01 = load_rr01(args.rr01_source)
    if args.writer:
        raise SystemExit(writer(rr01, args.output, args.writer))
    run(args.rr01_source.resolve(), args.output.resolve())
