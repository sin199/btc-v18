#!/usr/bin/env bash
# Run from research/shared/direction-regimes. Use a new results directory for every attempt.
set -euo pipefail
if [[ $# != 1 && $# != 7 ]]; then
    echo "usage: bash spot/replay_all.sh NEW [MINUTES CASH_SECONDS UM_AGG MATCH_CACHE CHECK72 CHECK14]" >&2
    exit 2
fi
export PYTHONDONTWRITEBYTECODE=1 OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 MKL_NUM_THREADS=1
mkdir "$1"
out=$(cd "$1" && pwd)
export TMPDIR="$out"
export DECODER="$out/decode"
python3 -c 'import sys; sys.exit(0 if __debug__ else "Python assertions required")'
(
    cd spot
    for f in *.sha256; do sha256sum --quiet -c "$f"; done
)
g++ -std=c++17 -O3 -Wall -Wextra -Werror spot/prints/decode.cpp -o "$DECODER"
python3 -m unittest discover -s spot -t .
python3 -m spot.offline
python3 -m spot.quality.score spot/quality/locked "$out/quick"
diff -qr spot/quality/results "$out/quick"
if [[ $# == 1 ]]; then
    bash spot/replay.sh "$out/rg05"
    echo 'Published evidence replay passed. No raw archive verification requested.'
    exit 0
fi
minute=$2
cash=$3
agg=$4
raw=$5
sample=$6
days=$7
# Parent tape is reconstructed first. Include the cross-month settlement sources.
python3 -m tape.archive "$agg" tape/sources.csv "$out/agg.csv"
cmp tape/locked/archives.csv "$out/agg.csv"
python3 - "$minute" <<'PY'
from pathlib import Path
import sys
from spot.build import minute_sources
for month, arrays in minute_sources(Path(sys.argv[1]), ['perp','spot','fee','mark']):
    pass
PY
bash spot/replay.sh "$out/rg05" "$minute" "$cash" "$agg"
python3 -m spot.prints.collect "$DECODER" "$raw" "$out/rollup.csv"
cmp spot/prints/rollup.csv "$out/rollup.csv"
python3 -m spot.prints.fit "$raw" "$out/rollup.csv" "$out/locked"
diff -qr spot/prints/locked "$out/locked"
python3 -m spot.prints.score_v2 "$raw" "$out/rollup.csv" "$out/locked" "$agg" "$cash" "$minute" "$out/rg06"
diff -qr spot/prints/results "$out/rg06"
python3 -m spot.prints.readback "$sample" "$out/readback.csv"
cmp spot/prints/readback.csv "$out/readback.csv"
python3 -m spot.prints.audit "$raw" "$agg" "$minute" "$out/readback.csv" "$out/review6.json"
cmp spot/prints/check.json "$out/review6.json"
python3 -m spot.quality.reconcile "$raw" "$minute" "$out/predictions"
diff -qr spot/quality/locked "$out/predictions"
python3 -m spot.quality.score "$out/predictions" "$out/rg07"
diff -qr spot/quality/results "$out/rg07"
python3 -m spot.quality.audit "$raw" "$minute" "$out/review7"
diff -qr spot/quality/review "$out/review7"
python3 -m spot.mismatch.fetch "$days" "$out/check14.csv"
cmp spot/mismatch/sources.csv "$out/check14.csv"
python3 -m spot.mismatch.minutes "$days" "$minute" "$out/days" "$out/check14.csv"
diff -qr spot/mismatch/daily "$out/days"
python3 -m spot.mismatch.windows "$raw" "$minute" "$out/days" "$out/rg08"
diff -qr spot/mismatch/results "$out/rg08"
python3 -m spot.mismatch.review "$DECODER" "$days" "$minute" "$raw" "$out/review8"
diff -qr spot/mismatch/review "$out/review8"
echo 'RG05–08 results and independent checks match, including archive fingerprints and derived caches.'
