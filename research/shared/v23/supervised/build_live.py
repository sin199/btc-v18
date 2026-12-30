"""Build the public V23 static payload from the checked-out research files."""
import argparse
import hashlib
from pathlib import Path
import shutil

HERE = Path(__file__).resolve().parent
STATIC = ("index.html", "contribute.html", "style.css", "app.mjs", "market.mjs", "model.mjs",
          "direction.mjs", "d6.mjs", "local.mjs", "guard.mjs", "ledger.mjs", "confidence.mjs", "opportunity.mjs", "advisor.mjs")


def build(destination):
    assets = [(HERE / "live" / name, name) for name in STATIC]
    assets += [
        (HERE.parent / "confidence" / "overlap.json", "overlap.json"),
        (HERE.parent / "confidence" / "bands.json", "bands.json"),
        (HERE.parent / "confidence" / "results" / "study.html", "study.html"),
        (HERE.parent / "confidence" / "reference" / "okx.json", "c1-okx.json"),
        (HERE.parent / "confidence" / "reference" / "bn.json", "c1-bn.json"),
        (HERE.parent / "confidence" / "q1results/reference" / "okx.json", "q1-okx.json"),
        (HERE.parent / "confidence" / "q1results/reference" / "bn.json", "q1-bn.json"),
        (HERE / "frozen" / "bn.json", "bn.json"),
        (HERE / "frozen" / "okx.json", "okx.json"),
        (HERE.parent / "forward" / "weights" / "bn.json", "d1-bn.json"),
        (HERE.parent / "forward" / "weights" / "okx.json", "d1-okx.json"),
        (HERE.parent / "d6" / "weights" / "bn.json", "d6-bn.json"),
        (HERE.parent / "d6" / "weights" / "okx.json", "d6-okx.json"),
        (HERE.parent / "d6" / "local_weights" / "bn.json", "local-bn.json"),
        (HERE.parent / "d6" / "local_weights" / "okx.json", "local-okx.json"),
        (HERE / "results" / "V23-training.html", "V23-training.html"),
        (HERE.parent / "d4" / "stage" / "V23-D4.html", "V23-D4.html"),
    ]
    for source, _ in assets:
        if not source.is_file():
            raise FileNotFoundError(source)
    destination.mkdir(parents=True, exist_ok=False)
    for source, name in assets:
        path = destination / name
        shutil.copyfile(source, path)
        checksum = hashlib.sha256(path.read_bytes()).hexdigest()
        print(checksum, name)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("destination", type=Path)
    build(parser.parse_args().destination)
