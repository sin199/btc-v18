"""Run V23 offline acceptance checks. No account, network client or writeback."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
import re
import subprocess
import sys
import time

import trust

HERE = Path(__file__).resolve().parent
SUPERVISED = HERE.parent / "supervised"
TESTS = ("guard_ledger", "storage", "answers", "market", "review", "receipts", "live")


def git(*args, cwd=HERE):
    # Even a missing SHA in a partial clone must not initiate a lazy network fetch.
    env = dict(os.environ, GIT_NO_LAZY_FETCH="1", GIT_ALLOW_PROTOCOL="")
    return subprocess.check_output(["git", *args], cwd=cwd, env=env,
                                   text=True, timeout=30).strip()


def check_base(base, cwd=HERE):
    if not re.fullmatch("[0-9a-f]{40}", base):
        raise ValueError("supply a full base commit SHA")
    if git("rev-parse", base + "^{commit}", cwd=cwd) != base:
        raise ValueError("invalid base commit")
    # Compare the *whole directory tree* per existing case, including deletions,
    # additions, mode changes and attempts to rewrite review.json too.
    def trees(ref):
        entries = git("ls-tree", "-z", ref, "--", "cases/", cwd=cwd)
        return {path: blob for blob, path in
                (entry.split("\t", 1) for entry in entries.split("\0") if entry)}

    before, now = trees(base), trees("HEAD")
    for path, tree in before.items():
        if now.get(path) != tree:
            raise ValueError(f"FROZEN {path}: use a new case ID")


def check_checkout(expected):
    head = git("rev-parse", "HEAD")
    if expected is not None and expected != head:
        raise ValueError(f"HEAD changed: {head}")
    if git("status", "--porcelain", "--untracked-files=all"):
        raise ValueError("clean candidate required for exact-commit verification")
    return head


def run(job):
    directory, command, budget = job
    start = time.monotonic()
    label = " ".join(command[1:])
    try:
        proc = subprocess.run(command, cwd=directory, timeout=budget,
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                              encoding="utf-8", errors="replace")
        passed = proc.returncode == 0
        detail = proc.stdout.strip()
    except (OSError, subprocess.TimeoutExpired) as exc:
        passed, detail = False, str(exc)
    elapsed = time.monotonic() - start
    print(f"{'PASS' if passed else 'FAIL'} {label} ({elapsed:.2f}s / {budget}s)\n{detail}",
          flush=True)
    return passed


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", help="compare committed cases to the exact base SHA")
    parser.add_argument("--expect-head", help="require clean checkout of this exact SHA")
    args = parser.parse_args()
    start = time.monotonic()
    head = None
    if args.base or args.expect_head is not None:
        head = check_checkout(args.expect_head)
        print("Testing commit", head, flush=True)
        trust.verify_history(trust.Git(HERE), head, base=args.base)
    else:
        print("Draft/local replay only; use --expect-head and --base for trusted archive acceptance",
              flush=True)
    jobs = [(HERE, [sys.executable, "-B", "gate.py"], 30),
            (HERE, [sys.executable, "-B", "-m", "unittest", "-v",
                    "test_boundaries", "test_faults"], 60),
            # Discover all tests so future Agent additions are not silently omitted.
            # The old regression suite keeps its original independent 60s budget.
            (HERE, [sys.executable, "-B", "-m", "unittest", "discover", "-v"], 240)]
    for name in TESTS:
        flags = ["--experimental-vm-modules"] if name == "live" else []
        jobs.append((SUPERVISED, ["node", *flags, f"test_{name}.mjs"], 30))
    with ThreadPoolExecutor(max_workers=3) as pool:
        results = list(pool.map(run, jobs))
    if head:
        check_checkout(head)
    print(f"{sum(results)}/{len(jobs)} offline checks passed in {time.monotonic() - start:.2f}s")
    return 0 if all(results) else 1


if __name__ == "__main__":
    sys.exit(main())
