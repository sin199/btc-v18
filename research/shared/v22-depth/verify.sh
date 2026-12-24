#!/bin/sh
# Called from the research directory in a full, clean clone.
set -eu
export OPENBLAS_NUM_THREADS=1
test "$(git rev-parse --is-shallow-repository)" = false
sha256sum -c --quiet LOCK.sha256
python -B -m unittest discover -s . -p 'test_*.py'
python -B audit.py "$@"
python -B - <<'PY'
from ledger import ROOT, files, read
wall = read(ROOT / "asof.json")["ms"]
for run in range(2):
    for name, expected in files(wall).items():
        if (ROOT / name).read_bytes() != expected.encode():
            raise AssertionError((run, name))
print("Both replays matched the published ledger, status and cutoff byte-for-byte.")
PY
