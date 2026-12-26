#!/usr/bin/env bash
# The abandoned dual-clock calculation is deliberately not rerun or patched.
set -euo pipefail
if [[ $# != 4 ]]; then
    echo "usage: bash spot/delay/replay_attribution.sh NEW RG06_SECONDS RG09_SECONDS CHECK_GAP" >&2
    exit 2
fi
export PYTHONDONTWRITEBYTECODE=1 OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 MKL_NUM_THREADS=1
mkdir "$1"
out=$(cd "$1" && pwd)
export TMPDIR="$out"
(
    cd spot
    for f in *.sha256; do sha256sum --quiet -c "$f"; done
)
python3 -m unittest spot.delay.test_attribution
python3 -m spot.delay.gap "$3" "$4" "$out/gap.json"
cmp spot/delay/gap.json "$out/gap.json"
python3 -m spot.delay.original "$2" "$out/results"
diff -qr spot/delay/original_results "$out/results"
python3 -m spot.delay.review_original "$2" "$out/check.json"
cmp spot/delay/check_original.json "$out/check.json"
echo 'Original-clock attribution and independent check of the alternate clock gap match.'
