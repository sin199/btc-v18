"""Bounded local experiment. Only public GETs and fast-forward pushes to the study branch."""
import argparse
import fcntl
import gzip
import json
import os
from pathlib import Path
import subprocess
import sys
import time
import traceback
from urllib.parse import urlencode

import collect
from live import (DIR, BEGIN, END, SLOTS, FINAL, GRACE, REF, H, M, F, EXIT,
                  stamp, folder, read, url, parse, features, prices, predict, block,
                  timely)
from report import files

API = "https://api.github.com/repos/sin199/btc-v18/activity"
REPORTS = ["ledger.csv", "STATUS.md", "asof.json"]


def now():
    return time.time_ns() // 10**6


def git(*args):
    return subprocess.run(["git", *args], cwd=DIR, check=True, text=True, capture_output=True,
                          timeout=40, env=dict(os.environ, GIT_TERMINAL_PROMPT="0")).stdout.strip()


def state_dir():
    path = Path(git("rev-parse", "--absolute-git-dir"))/"v2209"
    path.mkdir(exist_ok=True)
    return path


def remote():
    return git("ls-remote", "--exit-code", "origin", REF).split()[0]


def setup():
    assert git("symbolic-ref", "HEAD") == REF
    assert git("remote", "get-url", "--push", "origin") == git("remote", "get-url", "origin")
    assert git("remote", "get-url", "origin") in ("https://github.com/sin199/btc-v18.git",
                                                  "https://github.com/sin199/btc-v18")
    subprocess.run(["sha256sum", "-c", "--quiet", "LOCK.sha256"], cwd=DIR, check=True)
    state = state_dir()
    if (state/"restricted").exists():
        raise PermissionError("access denied, stopped")
    return state


def sync(state):
    pending = state/"pending"
    local = git("rev-parse", "HEAD")
    if pending.exists():
        assert local == pending.read_text()
        git("push", "origin", "HEAD:"+REF)
    if remote() != local:
        raise RuntimeError("remote diverged, stop and reconcile without rewriting history")
    if pending.exists():
        pending.unlink()


def atomic(path, data, replace=False):
    tmp = path.with_name("."+path.name+".local")
    with tmp.open("wb") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    if replace:
        os.replace(tmp, path)
    else:
        os.link(tmp, path)
        tmp.unlink()


def save(path, obj):
    data = json.dumps(obj, sort_keys=True, allow_nan=False, indent=2).encode()+b"\n"
    atomic(path, data)


def publish(state, title, paths):
    assert git("symbolic-ref", "HEAD") == REF
    assert not git("diff", "--cached", "--name-only", "--", ":/")
    for name, data in files(now()).items():
        atomic(DIR/name, data.encode(), replace=True)
    extra = [str(p.relative_to(DIR)) for p in paths]
    for p in extra:
        assert p.startswith("records/") and not git("ls-files", "--", p), p
    allow = REPORTS + extra
    git("add", "--", *allow)
    git("diff", "--cached", "--check")
    git("commit", "-m", "V22-09 "+title, "--only", "--", *allow)
    sha = git("rev-parse", "HEAD")
    atomic(state/"pending", sha.encode())
    sync(state)
    print(stamp(now()), title, sha, flush=True)
    return sha


def attempts(state, t, closing):
    path = state/str(t)/("price" if closing else "prefix")
    path.mkdir(exist_ok=True, parents=True)
    return path


def fetch(state, t, closing):
    cache = attempts(state, t, closing)
    path = cache/f"{len(list(cache.glob('*.json'))):05}.json"
    try:
        collect.fetch(path, url(t, closing))
    except RuntimeError:
        if collect.HALT.is_set():
            (state/"restricted").touch()
            raise PermissionError("OKX stopped")
        raise
    return read(path)


def previous(t):
    prior = {}
    for s in range(block(t) or t, t, H):
        r = folder(s)
        proof = read(r/"proof.json")
        if proof and git("ls-files", "--", str(r/"proof.json")) and timely(s, proof["event"], proof["commit"]):
            prior[s] = read(r/"forecast.json")["gate"]
    return prior


def capture(state, t):
    root = folder(t)
    pred = root/"forecast.json"
    prefix = root/"input.json.gz"
    cache = attempts(state, t, False)
    if not prefix.exists():
        requests = [read(p) for p in sorted(cache.glob("*.json"))]
        if not any(features(t, parse(t, req)) is not None for req in requests):
            while now() < t+3*M:
                req = fetch(state, t, False)
                requests.append(req)
                if features(t, parse(t, req)) is not None:
                    break
                time.sleep(8)
        root.mkdir(exist_ok=True, parents=True)
        atomic(prefix, gzip.compress(json.dumps(requests, sort_keys=True).encode(), mtime=0))
    requests = json.loads(gzip.decompress(prefix.read_bytes()))
    if not pred.exists() and now() < t+F:
        for req in requests:
            vector = features(t, parse(t, req))
            if vector is not None:
                save(pred, predict(t, vector, previous(t)))
                break
    return [prefix, pred] if pred.exists() else [prefix]


def events(count=30):
    query = urlencode(dict(ref=REF, activity_type="push", per_page=count))
    proc = subprocess.run(["curl", "-q", "-fsS", "--max-time", "12", API+"?"+query],
                          capture_output=True, check=True)
    data = json.loads(proc.stdout)
    if not isinstance(data, list):
        raise ValueError("activity endpoint unavailable")
    keys = ("id", "timestamp", "activity_type", "ref", "before", "after")
    return {event["after"]:{k:event[k] for k in keys} for event in data
            if event["ref"] == REF and event["activity_type"] == "push"}


def proof_for(t, table):
    path = str((folder(t)/"forecast.json").relative_to(DIR))
    sha = git("log", "-1", "--diff-filter=A", "--format=%H", "--", path)
    event = table.get(sha)
    if not sha or not event:
        return None
    assert git("rev-parse", sha+"^") == event["before"]
    assert not git("diff", sha, "--", path)
    print("GitHub activity", t, sha, event["timestamp"], timely(t, event, sha), flush=True)
    return dict(commit=sha, event=event)


def settle(state, t):
    cache = attempts(state, t, True)
    requests = [read(p) for p in sorted(cache.glob("*.json"))]
    if not any(prices(t, parse(t, req, True)) for req in requests) and now() < t+GRACE:
        requests.append(fetch(state, t, True))
    for i, req in enumerate(requests):
        if prices(t, parse(t, req, True)):
            return dict(T=t, prior=requests[:i], request=req)


def recover(state, t):
    """Retrieve receipts and prices only for already published predictions."""
    extra = []
    table = None
    tracked = set(git("ls-files", "--", "records").splitlines())
    for s in reversed(SLOTS):
        if s > t or now() < s+EXIT:
            continue
        root = folder(s)
        pred, proof, close = (root/x for x in ("forecast.json", "proof.json", "close.json"))
        if str(pred.relative_to(DIR)) not in tracked or str(close.relative_to(DIR)) in tracked:
            continue
        if not proof.exists() and now() < s+GRACE:
            if table is None:
                table = events(80)
            item = proof_for(s, table)
            if item:
                save(proof, item)
        if not proof.exists():
            continue
        if str(proof.relative_to(DIR)) not in tracked:
            extra.append(proof)
        item = read(proof)
        if not timely(s, item["event"], item["commit"]):
            continue
        if not close.exists():
            resolved = settle(state, s)
            if resolved:
                save(close, resolved)
            elif now() >= s+GRACE:
                failed = root/"no_price.json"
                if not failed.exists():
                    save(failed, [read(p) for p in sorted(attempts(state,s,True).glob("*.json"))])
                if str(failed.relative_to(DIR)) not in tracked:
                    extra.append(failed)
        if close.exists() and str(close.relative_to(DIR)) not in tracked:
            extra.append(close)
    return extra


def tick(state):
    sync(state)
    wall = now()
    t = wall-wall%H
    if wall < BEGIN:
        return
    if t in SLOTS and t+10_000 <= wall < t+F:
        root = folder(t)
        if ((wall < t+3*M or (root/"input.json.gz").exists() or
             list(attempts(state, t, False).glob("*.json")))
                and not git("ls-files", "--", str(root/"input.json.gz"))):
            paths = capture(state, t)
            rec = read(root/"forecast.json")
            signal = ("UP" if rec["side"] > 0 else "DOWN")+" "+rec["gate"] if rec else "NO INPUT"
            publish(state, f"{stamp(t)} {signal} before settlement", paths)
            if rec:
                # A diagnostic only. Re-fetch the same public push at settlement.
                proof_for(t, events())
            return
    paths = recover(state, t)
    last = read(DIR/"asof.json")["ms"]
    prior = max((s+EXIT for s in SLOTS if s+EXIT <= now()), default=0)
    if paths or last < prior or last < END <= now() or last < FINAL <= now():
        publish(state, f"score only prior published forecasts through {stamp(now())}", paths)


def next_tick(ms):
    base = ms-ms%H
    return min(s for s in (base+15_000, base+4*M, base+36*M, base+H+15_000,
                            END+30_000, FINAL+30_000) if s > ms)


def loop(watch):
    state = setup()
    with (state/"lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            print("worker already active")
            return
        while True:
            try:
                assert setup() == state
                tick(state)
            except PermissionError:
                raise
            except (subprocess.SubprocessError, OSError, ValueError):
                traceback.print_exc()
                if not watch:
                    raise
                time.sleep(20)
                if now() > FINAL+M:
                    raise
                continue
            if (not watch or now() >= FINAL or
                    (now() >= END and not any(x in (DIR/"ledger.csv").read_text()
                                              for x in ("PENDING", "UNVERIFIED")))):
                return
            wake = next_tick(now()) if now() >= BEGIN else BEGIN+15_000
            print("next tick", stamp(wake), flush=True)
            while now() < wake:
                time.sleep(min(30, max(0, (wake-now())/1000)))


def ensure():
    state = setup()
    if now() >= FINAL+M:
        print("window closed")
        return
    with (state/"lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            print("worker already active")
            return
    with (state/"watch.log").open("ab") as log:
        child = subprocess.Popen([sys.executable, "-B", str(DIR/"runner.py"), "--watch"],
                                 stdin=subprocess.DEVNULL, stdout=log, stderr=log,
                                 start_new_session=True, cwd=DIR)
        time.sleep(2)
        print("worker", child.pid, "exit", child.poll())
        if child.poll() not in (None, 0):
            raise RuntimeError("worker failed at launch")


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("do not disable assertions")
    cli = argparse.ArgumentParser()
    group = cli.add_mutually_exclusive_group(required=True)
    for mode in ("watch", "ensure", "tick"):
        group.add_argument("--"+mode, action="store_true")
    opt = cli.parse_args()
    if opt.ensure:
        ensure()
    else:
        loop(opt.watch)
