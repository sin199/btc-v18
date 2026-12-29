"""Build the public V23 static payload from the checked-out research files."""
import argparse
import hashlib
from pathlib import Path
import shutil

HERE = Path(__file__).resolve().parent
STATIC = ("index.html", "contribute.html", "style.css", "app.mjs", "market.mjs", "model.mjs",
          "direction.mjs", "d5.mjs", "ledger.mjs")


def build(destination):
    assets = [(HERE / "live" / name, name) for name in STATIC]
    assets += [
        (HERE / "frozen" / "bn.json", "bn.json"),
        (HERE / "frozen" / "okx.json", "okx.json"),
        (HERE.parent / "forward" / "weights" / "bn.json", "d1-bn.json"),
        (HERE.parent / "forward" / "weights" / "okx.json", "d1-okx.json"),
        (HERE.parent / "d5" / "weights" / "bn.json", "d5-bn.json"),
        (HERE.parent / "d5" / "weights" / "okx.json", "d5-okx.json"),
        (HERE.parent / "d5" / "V23-D5.html", "V23-D5.html"),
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
