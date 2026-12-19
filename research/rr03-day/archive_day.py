"""Pack completed one-hour blocks without rewriting any earlier evidence."""
import argparse
import gzip
from hashlib import sha256
import io
import json
from pathlib import Path
import time

from sources import module

previous = module("audit")
STEP = previous.STEP
LIMIT = previous.LIMIT


def write_once(path, body):
    if path.exists():
        previous.require(path.read_bytes() == body, f"archived content differs for {path}")
        return
    with path.open("xb") as out:
        out.write(body)


def files(folder):
    result = {}
    for path in sorted(folder.rglob("*")):
        if not path.is_file() or path.name == "writer.lock":
            continue
        data = path.read_bytes()
        item = json.loads(data)
        previous.require(previous.checksum(item) == sha256(data).hexdigest(),
                         f"non-canonical data in {path}")
        result[path.relative_to(folder).as_posix()] = item
    return result


def block(live, closes):
    stream = io.BytesIO()
    with gzip.GzipFile(fileobj=stream, mode="wb", filename="", mtime=0) as out:
        for close in closes:
            data = {k: files(live / str(close) / k) for k in previous.VENUES}
            record = json.dumps(dict(close_ms=close, files=data), sort_keys=True, separators=(",", ":"),
                                ensure_ascii=False, allow_nan=False)
            out.write((record + "\n").encode())
    return stream.getvalue()


def pack(live, dest):
    run = json.loads((live / "run.json").read_bytes())
    current = time.time_ns() // 1_000_000
    dest.mkdir(parents=True, exist_ok=True)
    for name in ("run.json", "preflight-bn.json", "preflight-okx.json", "late-bn.json", "late-okx.json"):
        if (live / name).exists():
            write_once(dest / name, (live / name).read_bytes())
    finished = live / "finished.json"
    count = 0
    for hour in range(24):
        start = run["start_ms"] + hour * 12 * STEP
        if current < start + 12 * STEP + LIMIT + 30_000 and not finished.exists():
            break
        closes = range(start + STEP, start + 12 * STEP + 1, STEP)
        write_once(dest / f"h{hour:02d}.jsonl.gz", block(live, closes))
        count += 1
    if finished.exists():
        previous.require(current > run["end_ms"] + LIMIT, "premature finalization")
        write_once(dest / "finished.json", finished.read_bytes())
    print(f"{count}/24 complete blocks archived, final={finished.exists()}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("live", type=Path)
    parser.add_argument("dest", type=Path)
    args = parser.parse_args()
    pack(args.live, args.dest)
