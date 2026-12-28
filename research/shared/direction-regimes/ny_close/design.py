"""Shared accounting choices. Observation units are local weekdays and unique UTC minutes."""
from pathlib import Path
from hashlib import sha256

from onset_clock.source import START, END, DAY, M, DATES, check, save, dump, digest
from paired_impact.base import inputs

ROOT = Path(__file__).resolve().parent
BEFORE = ROOT.parent / "paired_impact"
PLAN = "fffe0131bf2903b9b98fb672a7f6b992c32caac9"
BASE = "d02526863775a79d5bdb77eed28a0302d700a84f"
CLOCKS = ("14:50", "15:50")
MAIN = (180, 360)
LAGS = (90, 180, 210, 270, 330, 360, 390)
ARMS = ("W", "P", "trend15", "fade15", "fade50", "long", "short")
HEAD = ["r50", "r10", "range50", "location"]
FULL = HEAD + ["basis48", "perp50", "perp10", "spot48", "spot8"]


def verify(*stages):
    check(digest(ROOT/"PLAN.md") == "4dc530d9f2b99ed9a08c04332116be1a8397fbc07b127618af93221a36b4f44b", "changed registration")
    check(digest(BEFORE/"REVIEW.sha256") ==
          "0960f43611c8e3fe7e14c6d44293a67cffb2de9dd5318219c153d0c6ba3f7c45", "predecessor")
    for name in stages:
        seen = set()
        for row in (ROOT/(name+".sha256")).read_text().splitlines():
            key, rel = row.split("  ")
            path = ROOT/rel
            check(ROOT in path.resolve().parents and rel not in seen and digest(path) == key, rel)
            seen.add(rel)
        check(seen, name)


def fingerprint(x):
    return sha256(x.astype("<i8").tobytes(order="C")).hexdigest()
