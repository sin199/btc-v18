"""Read RR-03 snapshots without controlling the collector. Seal prospective decisions once."""
import argparse
import fcntl
import json
import os
from pathlib import Path
import tempfile
import time

from model import (DEADLINE, F, FIN, RUN_SHA, STEP, WARM, canonical, decide,
                   digest, from_snapshot, identity, need, state, update)


def now():
    return time.time_ns()//1_000_000


def once(path, data, cutoff=None):
    """Publish a synced temporary file with an exclusive link. Never replace."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, prefix=".stage-") as temp:
        temp.write(canonical(data))
        temp.flush()
        os.fsync(temp.fileno())
        if cutoff is not None and now() > cutoff:
            return False
        os.link(temp.name, path)
        d = os.open(path.parent, os.O_DIRECTORY)
        try:
            os.fsync(d)
        finally:
            os.close(d)
    return True


def read(path):
    return json.loads(path.read_bytes())


def bound_inputs(chunks):
    return digest(canonical([digest(chunk) if chunk is not None else None for chunk in chunks]))


def timely(folder, t):
    dest = folder / f"{t}.json"
    proof = folder / f"{t}.proof.json"
    ack = folder / f"{t}.ack.json"
    if not dest.exists() or not proof.exists() or not ack.exists():
        return None
    doc, receipt = read(dest), read(proof)
    need(digest(dest.read_bytes()) == receipt["sha256"] and doc["prediction"]["t"] == t,
         "altered decision")
    witness = read(ack)
    need(witness["proof_sha"] == digest(proof.read_bytes()), "altered proof")
    if (t+STEP <= doc["recorded_ms"] <= receipt["completed_ms"]
            <= witness["proof_synced_ms"] <= t+STEP+DEADLINE):
        return doc["prediction"]
    return None


def process(live, folder):
    need(digest((live/"run.json").read_bytes()) == RUN_SHA, "wrong RR-03 run")
    path = folder / "manifest.json"
    if not path.exists():
        need(now() < F, "late initialization prohibited")
        once(path, dict(created_ms=now(), **identity()))
    manifest = read(path)
    need(manifest["created_ms"] < F and all(manifest[k] == v for k, v in identity().items()),
         "different code, plan or start time")
    key = digest(path.read_bytes())
    prev, rows, chunks = state(), [], []
    for t in range(WARM, FIN-12*STEP, STEP):
        close = t+STEP
        cutoff = close+DEADLINE
        src = live / str(close) / "okx" / "snapshot.json"
        while now() < close:
            time.sleep(min(30, max(0, (close-now())/1000)))
        while not src.exists() and now() < cutoff-500:
            time.sleep(.1)
        raw = src.read_bytes() if src.exists() else None
        row = from_snapshot(json.loads(raw), t) if raw else None
        chunks.append(raw)
        rows.append(row)
        if t < F:
            continue
        dest = folder / f"{t}.json"
        proof = folder / f"{t}.proof.json"
        if not dest.exists() and not proof.exists() and close <= now() <= cutoff:
            pred = decide(t, rows[-76:], prev)
            doc = dict(prediction=pred, manifest=key, inputs=bound_inputs(chunks[-76:]),
                       recorded_ms=now())
            if once(dest, doc, cutoff):
                receipt = dict(completed_ms=now(), sha256=digest(dest.read_bytes()))
                if once(proof, receipt, cutoff):
                    once(folder / f"{t}.ack.json", dict(proof_synced_ms=now(),
                         proof_sha=digest(proof.read_bytes())))
        sent = timely(folder, t)
        prev = update(prev, sent)
        print(close, "recorded" if sent else "missing", flush=True)
    if not (folder/"complete.json").exists():
        once(folder/"complete.json", dict(ended_ms=now(), manifest=key))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("live", type=Path)
    parser.add_argument("folder", type=Path)
    args = parser.parse_args()
    args.folder.mkdir(parents=True, exist_ok=True)
    with (args.folder/"lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        process(args.live, args.folder)

