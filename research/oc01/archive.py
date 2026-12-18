"""Copy committed public snapshots and OC-01 records without rewriting a checkpoint."""
import argparse
import gzip
import json
from pathlib import Path
import time

from model import (F, FIN, RUN_SHA, STEP, WARM, canonical, digest, identity, need)


def stamp():
    return time.time_ns()//1_000_000


def immutable(path, data):
    if path.exists():
        need(path.read_bytes() == data, f"archive conflict at {path}")
    else:
        with path.open("xb") as f:
            f.write(data)


def record(path):
    if not path.exists():
        return None
    data = path.read_bytes()
    obj = json.loads(data)
    need(data == canonical(obj), f"unexpected serialization of {path}")
    return obj


def block(rr, live, hour):
    chunks = []
    for j in range(12*hour, 12*hour+12):
        t = WARM+j*STEP
        raw = record(rr / str(t+STEP) / "okx" / "snapshot.json")
        chunks.append(canonical(dict(t=t, snapshot=raw,
            decision=record(live/f"{t}.json"), proof=record(live/f"{t}.proof.json"),
            ack=record(live/f"{t}.ack.json"))))
    return gzip.compress(b"".join(chunks), mtime=0)


def pack(rr, live, dest):
    dest.mkdir(parents=True, exist_ok=True)
    run = (rr/"run.json").read_bytes()
    need(digest(run) == RUN_SHA, "wrong RR-03 run")
    immutable(dest/"run.json", run)
    manifest = record(live/"manifest.json")
    need(manifest["created_ms"] < F and all(manifest[k] == v for k,v in identity().items()),
         "wrong OC-01 run")
    immutable(dest/"manifest.json", canonical(manifest))
    n = 0
    for hour in range(24):
        if stamp() < WARM+(hour+1)*12*STEP+90000:
            break
        immutable(dest/f"h{hour:02d}.jsonl.gz", block(rr, live, hour))
        n += 1
    if n == 24:
        need(stamp() > FIN+60000 and (rr/"finished.json").exists(), "RR-03 not settled")
        immutable(dest/"finished.json", (rr/"finished.json").read_bytes())
        if (live/"complete.json").exists():
            immutable(dest/"complete.json", (live/"complete.json").read_bytes())
    print(f"OC-01 archived {n}/24 hours including warm-up")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for field in ("rr", "live", "dest"):
        parser.add_argument(field, type=Path)
    pack(**vars(parser.parse_args()))

