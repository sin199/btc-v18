#!/bin/sh
# Run from the v22-live study directory in a full clone.
set -eu
export OPENBLAS_NUM_THREADS=1
sha256sum --quiet -c LOCK.sha256
python -B -m unittest test_live
python -B audit.py "$@"
python -B - <<'PY'
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

with TemporaryDirectory() as tmp:
    for tag in ("a", "b"):
        root = Path(tmp)
        out = root/tag
        fit = root/(tag+".json")
        subprocess.run([sys.executable,"-B","fit.py","train.jsonl.gz","--out",str(fit)],check=True)
        subprocess.run([sys.executable,"-B","report.py",str(out)],check=True)
        assert fit.read_bytes() == Path("model.json").read_bytes()
        for name in ("STATUS.md","ledger.csv","asof.json"):
            assert (out/name).read_bytes() == Path(name).read_bytes(), name
print("Two exact replays of the frozen fit and published scorecard matched.")
PY
