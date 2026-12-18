"""Bundle RR-02 canonical JSON files without changing any hashed bytes."""
import argparse
import json
from pathlib import Path


def pack(source, dest):
    dest.mkdir(parents=True, exist_ok=False)
    manifest = (source / "run.json").read_bytes()
    (dest / "run.json").write_bytes(manifest)
    for close in json.loads(manifest)["targets"]:
        directory = source / str(close)
        evidence = {}
        for path in sorted(directory.rglob("*")):
            if not path.is_file() or path.name == "writer.lock":
                continue
            data = path.read_bytes()
            obj = json.loads(data)
            canonical = json.dumps(obj, ensure_ascii=False, allow_nan=False, sort_keys=True,
                                   separators=(",", ":")) + "\n"
            if canonical.encode() != data:
                raise ValueError(f"not a canonical RR-02 file: {path.name}")
            key = path.relative_to(directory).as_posix()
            evidence[key] = obj
        with (dest / f"{close}.json").open("x", encoding="utf-8") as out:
            json.dump(evidence, out, indent=2, sort_keys=True, ensure_ascii=False, allow_nan=False)
            out.write("\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("dest", type=Path)
    args = parser.parse_args()
    pack(args.source, args.dest)
