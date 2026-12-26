#!/usr/bin/env bash
# Run from research/shared/direction-regimes. Provide distinct caches for RG06 and RG09.
set -euo pipefail
if [[ $# != 1 && $# != 4 ]]; then
    echo "usage: bash spot/transfer/replay.sh NEW [MINUTE_CACHE RG09_SECONDS RG09_SECOND_PASS]" >&2
    exit 2
fi
export PYTHONDONTWRITEBYTECODE=1 OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 MKL_NUM_THREADS=1
mkdir "$1"
out=$(cd "$1" && pwd)
export TMPDIR="$out"
python3 -c 'import sys; sys.exit(0 if __debug__ else "Python assertions required")'
(
    cd spot
    for f in *.sha256; do sha256sum --quiet -c "$f"; done
)
python3 -m unittest spot.transfer.test_transfer
python3 - <<'PY'
import json
import pandas as pd
from spot.transfer.archive import FOLDER
from spot.transfer.evaluate import tabulate
from spot.offline import compare
r = FOLDER/'results'
q = pd.read_csv(r/'quotes.csv.gz',float_precision='round_trip')
data, verdict = tabulate(FOLDER/'locked',q)
assert verdict==json.loads((r/'verdict.json').read_text())
for k,v in data.items():
    compare(v,r/(k+('.csv.gz' if k in ['ledger','monthly'] else '.csv')))
print('RG09 published outcomes and decisions reconcile.')
PY
if [[ $# == 1 ]]; then exit 0; fi
t=spot/transfer
g++ -std=c++17 -O3 -Wall -Wextra -Werror spot/prints/decode.cpp -o "$out/decode"
python3 - "$2" <<'PY'
from pathlib import Path
import sys
from spot.build import minute_sources
for k,v in minute_sources(Path(sys.argv[1]),['perp','mark','fee']):
    pass
PY
python3 -m spot.transfer.archive index "$3" "$out/sources.csv"
cmp "$out/sources.csv" "$t/sources.csv"
python3 -m spot.transfer.archive gather "$out/decode" "$3" "$out/sources.csv" "$out/rollup.csv"
cmp "$out/rollup.csv" "$t/rollup.csv"
python3 -m spot.transfer.lock "$3" "$2" "$out/rollup.csv" "$out/locked"
diff -qr "$t/locked" "$out/locked"
python3 -m spot.transfer.evaluate "$3" "$2" "$out/locked" "$out/results"
diff -qr "$t/results" "$out/results"
python3 -m spot.transfer.readback "$4" "$out/readback.csv"
cmp "$t/readback.csv" "$out/readback.csv"
python3 -m spot.transfer.audit "$3" "$2" "$out/readback.csv" "$out/check.json"
cmp "$t/check.json" "$out/check.json"
echo 'RG09 archive, forecast lock, outcome and independent implementation all match.'
