"""Bounded public observation. A single local writer, one frozen research ref."""
import argparse
import fcntl
import gzip
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys
import time
from urllib.parse import parse_qs, urlencode, urlsplit

import parsing
from ledger import (ROOT, REF, FIRST, END, STOP, M, H, EXIT, GRACE, SLOTS, REPORTS,
                    stamp, folder, read, timely, decision, files)

ORIGIN = "https://github.com/sin199/btc-v18.git"
API = "https://api.github.com/repos/sin199/btc-v18/activity"
PLAN = "4f21966b3aba5108ac80ea398a98c271a0845bc7"


def now():
    return time.time_ns() // 1_000_000


def git(*args):
    proc = subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True,
                          env=dict(os.environ, GIT_TERMINAL_PROMPT="0"), timeout=45)
    if proc.returncode:
        error = proc.stderr.lower()
        if any(k in error for k in ("denied", "403", "401", "451", "authentication failed",
                                    "could not read username", "not authorized")):
            raise PermissionError("git access refused")
        proc.check_returncode()
    return proc.stdout.strip()


def verify():
    if (git("symbolic-ref", "HEAD") != REF or git("remote", "get-url", "--all", "origin") != ORIGIN
            or git("remote", "get-url", "--push", "--all", "origin") != ORIGIN
            or git("rev-parse", "--is-shallow-repository") != "false"):
        raise RuntimeError("wrong ref, remote or incomplete history")
    git("merge-base", "--is-ancestor", PLAN, "HEAD")
    if git("diff", PLAN, "--name-only", "--", "PLAN.md"):
        raise RuntimeError("changed protocol")
    first = git("log", "--diff-filter=A", "--format=%H", "--", "LOCK.sha256")
    if not first or "\n" in first or git("diff", first, "--name-only", "--", "LOCK.sha256"):
        raise RuntimeError("lock was replaced")
    check = subprocess.run(["sha256sum", "-c", "--quiet", "LOCK.sha256"], cwd=ROOT)
    if check.returncode:
        raise RuntimeError("frozen file mismatch")
    state = Path(git("rev-parse", "--absolute-git-dir")) / "v2210"
    state.mkdir(exist_ok=True)
    if (state / "restricted").exists():
        raise PermissionError("stopped after denied access")
    return state


def remote():
    return git("ls-remote", "--exit-code", "origin", REF).split()[0]


def sync(state):
    local = git("rev-parse", "HEAD")
    other = remote()
    pending = state / "pending"
    if pending.exists():
        if pending.read_text() != local or other not in (local, git("rev-parse", "HEAD^")):
            raise RuntimeError("unresolved push, preserving state")
        if other != local:
            git("push", "origin", "HEAD:" + REF)
            other = remote()
    if other != local:
        raise RuntimeError("remote diverged, preserving both histories")
    pending.unlink(missing_ok=True)
    if git("status", "--porcelain"):
        raise RuntimeError("uncommitted files, inspect before continuing")


def atomic(path, data, replace=False):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name("." + path.name + ".local")
    with tmp.open("wb") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    if replace:
        os.replace(tmp, path)
    else:
        os.link(tmp, path)
        tmp.unlink()


def store(path, value):
    data = (json.dumps(value, sort_keys=True, allow_nan=False, separators=(",", ":"))+"\n").encode()
    atomic(path, gzip.compress(data, mtime=0) if path.suffix == ".gz" else data)


def publish(state, message, extra):
    if git("symbolic-ref", "HEAD") != REF or git("diff", "--cached", "--name-only", "--", ":/"):
        raise RuntimeError("unexpected branch or staged files")
    allow = list(REPORTS)
    for path, value in extra.items():
        name = str(path.relative_to(ROOT))
        if not name.startswith("records/") or git("ls-files", "--", name):
            raise RuntimeError("not a new observation")
        store(path, value)
        allow.append(name)
    for name, data in files(now()).items():
        atomic(ROOT / name, data.encode(), replace=True)
    git("add", "--", *allow)
    git("diff", "--cached", "--check")
    git("commit", "-m", "V22-10 " + message, "--only", "--", *allow)
    commit = git("rev-parse", "HEAD")
    atomic(state / "pending", commit.encode())
    sync(state)
    print(stamp(now()), message, commit, flush=True)


def request(url):
    start = time.time_ns()
    p = subprocess.run(["curl", "-q", "-sS", "--max-time", "9", "-w",
                        "\n%{http_code}\n%header{retry-after}\n%header{link}", url], capture_output=True)
    end = time.time_ns()
    body, status, retry, link = p.stdout.rsplit(b"\n", 3)
    req = dict(url=url, start_ns=start, end_ns=end, exit=p.returncode, status=int(status),
               retry=retry.decode("ascii", "replace"), sha256=sha256(body).hexdigest())
    if url.startswith(API+"?"):
        req["link"] = link.decode()
    if status == b"200":
        req["body"] = body.decode()
    return req


def check_access(req):
    if req["status"] in (401, 403, 451):
        raise PermissionError("HTTP access denied")
    if req["status"] == 200:
        try:
            body = json.loads(req["body"])
        except ValueError:
            return
        if isinstance(body, dict) and str(body.get("code", "0")) != "0":
            msg = str(body.get("msg", "")).lower()
            if any(s in msg for s in ("restricted", "not available in", "permission",
                                      "not allowed", "forbidden", "access denied")):
                raise PermissionError("public data unavailable in region")


def attempts(state, t, phase):
    cache = state / str(t) / phase
    return [read(p) for p in sorted(cache.glob("*.json"))]


def fetch(state, t, phase, kind, requests, stop):
    if now() >= stop:
        return False
    path = state / str(t) / phase / f"{len(requests):05d}.json"
    req = request(parsing.url(t, kind))
    store(path, req)
    check_access(req)
    requests.append(req)
    if req["status"] == 429 or req["retry"]:
        from email.utils import parsedate_to_datetime
        delay = req["retry"]
        try:
            delay = float(delay) if delay.isdigit() else parsedate_to_datetime(delay).timestamp()-time.time()
        except (TypeError, ValueError, OverflowError):
            delay = 60
        until = now() + int(1000 * max(60, delay))
        atomic(state / "pause", str(until).encode(), replace=True)
        raise TimeoutError("honour rate limit")
    time.sleep(.22)
    return True


def capture_depth(state, t, phase):
    start, end = parsing.PHASES[phase]
    if not t + start <= now() < t + end:
        return
    rows = attempts(state, t, phase)
    while not parsing.snapshot(t, phase, rows) and now() < t + end:
        if not fetch(state, t, phase, "book", rows, t + end):
            break
        if not parsing.snapshot(t, phase, rows):
            time.sleep(4)
    if parsing.snapshot(t, phase, rows):
        for k in ("flow", "oi", "index"):
            if not any(x["url"] == parsing.url(t, k) for x in rows):
                fetch(state, t, phase, k, rows, t + end)
    print(stamp(now()), stamp(t), phase, "book valid", bool(parsing.snapshot(t, phase, rows)),
          flush=True)


def forecast(state, t):
    raw = {k: attempts(state, t, k) for k in ("early", "late", "bars")}
    if all(parsing.snapshot(t, k, raw[k]) for k in ("early", "late")):
        while now() < t+3*M and not parsing.bars(t, raw["bars"]):
            if not fetch(state, t, "bars", "bars", raw["bars"], t+3*M):
                break
            if not parsing.bars(t, raw["bars"]):
                time.sleep(6)
    p = decision(t, raw)
    extra = {folder(t) / "input.json.gz": raw}
    label = "missing input"
    if p is not None:
        if now() >= t+5*M:
            print(stamp(t), "publication window expired, keeping only local input", flush=True)
            return
        extra[folder(t) / "forecast.json"] = p
        label = "publish paired forecast"
    publish(state, stamp(t) + " " + label, extra)


def events(after=None):
    opts = dict(ref=REF, activity_type="push", per_page=100)
    keys = ("id", "timestamp", "activity_type", "ref", "before", "after")
    table, seen = {}, set()
    while True:
        req = request(API + "?" + urlencode(opts))
        check_access(req)
        if req["exit"] or req["status"] != 200:
            raise OSError("temporary activity error")
        try:
            data = json.loads(req["body"])
        except ValueError as exc:
            raise OSError("malformed activity response") from exc
        if not isinstance(data, list):
            raise OSError("unexpected GitHub activity")
        table.update({e["after"]: {k: e[k] for k in keys} for e in data
                      if e["ref"] == REF and e["activity_type"] == "push"})
        if after is None or not data or min(e["timestamp"] for e in data) < stamp(after):
            return table
        links = [v.split(">")[0].strip().lstrip("<") for v in req["link"].split(",")
                 if 'rel="next"' in v]
        if not links:
            return table
        cursor, = parse_qs(urlsplit(links[0]).query)["after"]
        if cursor in seen:
            raise RuntimeError("repeated activity cursor")
        opts["after"] = cursor
        seen.add(cursor)


def receipt(t, table):
    tag = str((folder(t) / "forecast.json").relative_to(ROOT))
    sha = git("log", "-1", "--diff-filter=A", "--format=%H", "--", tag)
    event = table.get(sha)
    if not event:
        return None
    if git("rev-parse", sha+"^") != event["before"] or git("diff", sha, "--name-only", "--", tag):
        raise RuntimeError("forecast changed")
    proof = dict(commit=sha, event=event)
    print("GitHub", stamp(t), sha, event["timestamp"], timely(t, proof), flush=True)
    return proof


def recover(state, wall):
    """Resolve previously committed forecasts only. Never infer a missing direction."""
    table = None
    extra = {}
    tracked = set(git("ls-files", "--", "records").splitlines())
    for t in reversed(SLOTS):
        if t > wall:
            continue
        root = folder(t)
        def tracked_file(name):
            return str((root / name).relative_to(ROOT)) in tracked
        if not tracked_file("forecast.json") or tracked_file("close.json.gz"):
            continue
        proof = read(root / "proof.json")
        if not proof:
            cached = state / str(t) / "receipt.json"
            proof = read(cached)
            if not proof:
                try:
                    if table is None:
                        table = events()
                    proof = receipt(t, table)
                    if not proof and len(table) == 100 and wall >= t + 24*H:
                        proof = receipt(t, events(after=t))
                except PermissionError:
                    raise
                except OSError as exc:
                    print(stamp(wall), "activity unavailable", str(exc), flush=True)
                    table = {}
                if proof:
                    store(cached, proof)
            if proof and wall >= t + EXIT:
                extra[root / "proof.json"] = proof
        if wall < t+EXIT or not proof or not timely(t, proof):
            continue
        rows = attempts(state, t, "close")
        if not parsing.prices(t, rows) and now() < t+GRACE:
            fetch(state, t, "close", "close", rows, t+GRACE)
        if parsing.prices(t, rows) or now() >= t+GRACE:
            extra[root / "close.json.gz"] = rows
    return extra


def tick(state):
    sync(state)
    wall = now()
    if (state / "pause").exists() and int((state / "pause").read_text()) > wall:
        return
    h = wall - wall % H
    if h + H in SLOTS:
        for phase, (low, high) in parsing.PHASES.items():
            if h + H + low <= wall < h + H + high:
                capture_depth(state, h + H, phase)
                return
    if wall < FIRST or read(ROOT / "asof.json")["final"]:
        return
    if h in SLOTS and h+10_000 <= wall < h+5*M and not (folder(h)/"input.json.gz").exists():
        forecast(state, h)
        return
    if h in SLOTS and wall < h+10_000:
        return
    extra = recover(state, wall)
    last = read(ROOT / "asof.json")["ms"]
    prior = min(h if wall >= h+EXIT else h-H, SLOTS[-1])
    if (extra or (prior in SLOTS and last < prior+EXIT) or last < END <= wall
            or last < STOP <= wall):
        publish(state, "settlement check " + stamp(wall), extra)


def next_tick(ms):
    base = ms - ms % H
    schedule = [END+20_000, STOP+20_000]
    # The first samples are in the previous clock hour.
    for t in (base, base+H, base+2*H):
        if t in SLOTS:
            schedule.extend((t-235_000, t-70_000, t+20_000, t+120_000, t+240_000))
        if FIRST <= t < STOP:
            schedule.extend((t+36*M, t+48*M))
    return min(x for x in schedule if x > ms) if ms >= FIRST-H else FIRST-235_000


def step(state, watch):
    while True:
        try:
            if state != verify():
                raise RuntimeError("working tree changed")
            tick(state)
        except PermissionError:
            (state / "restricted").touch()
            raise
        except (subprocess.SubprocessError, OSError) as exc:
            print(stamp(now()), type(exc).__name__, str(exc), flush=True)
            if not watch or now() >= STOP+M:
                raise
            time.sleep(12)
            continue
        if not watch or read(ROOT / "asof.json")["final"]:
            return
        wall = now()
        if wall >= STOP:
            if wall >= STOP + M:
                raise RuntimeError("verify final report manually")
            time.sleep(3)
            continue
        wake = next_tick(wall)
        print("next tick", stamp(wake), flush=True)
        while now() < wake:
            time.sleep(min(25, max(0, (wake-now())/1000)))


def main(mode):
    if not __debug__:
        raise RuntimeError("assertions required")
    state = verify()
    with (state / "lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            print("worker already active")
            return
        try:
            if read(ROOT / "asof.json")["final"]:
                sync(state)
                print("observation closed")
                return
            if mode != "ensure":
                step(state, mode == "watch")
                return
            sync(state)
        except PermissionError:
            (state / "restricted").touch()
            raise
    with (state / "watch.log").open("ab") as log:
        child = subprocess.Popen([sys.executable, "-B", str(ROOT/"runner.py"), "--watch"],
                                 stdin=subprocess.DEVNULL, stdout=log, stderr=log,
                                 start_new_session=True, cwd=ROOT)
        time.sleep(2)
        print("worker", child.pid, "exit", child.poll())
        if child.poll() not in (None, 0):
            raise RuntimeError("failed at launch")


if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    modes = cli.add_mutually_exclusive_group(required=True)
    for mode in ("ensure", "watch", "tick"):
        modes.add_argument("--"+mode, action="store_const", const=mode, dest="mode")
    main(cli.parse_args().mode)
