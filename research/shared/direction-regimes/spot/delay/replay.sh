#!/usr/bin/env bash
set -euo pipefail
if [[ $# != 3 ]]; then
    echo "usage: bash spot/delay/replay.sh NEW RG06_SECONDS RG09_SECONDS" >&2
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
python3 -m unittest spot.delay.test_measure
python3 -m spot.delay.measure "$2" "$3" "$out/results"
diff -qr spot/delay/results "$out/results"
python3 -m spot.delay.verify "$2" "$3" "$out/check.json"
cmp spot/delay/check.json "$out/check.json"
echo '181 receipt scenarios match for both clocks.'
