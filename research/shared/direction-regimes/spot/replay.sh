#!/usr/bin/env bash
# Launch from research/shared/direction-regimes. All writes go to the new folder.
set -euo pipefail
export PYTHONDONTWRITEBYTECODE=1 OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 MKL_NUM_THREADS=1
if [[ $# != 1 && $# != 4 ]]; then
    echo "usage: bash spot/replay.sh NEW_DIR [MINUTE_CACHE SPOT_SECOND_CACHE AGG_SECONDS]" >&2
    exit 2
fi
mkdir "$1"
target=$(cd "$1" && pwd)
export TMPDIR="$target"
(
    cd spot
    for hash in PLAN SOURCE TRAIN ARCHIVES LOCK SCORE RESULT VERIFY; do
        sha256sum --quiet -c "$hash.sha256"
    done
)
python3 -m unittest spot.test_build spot.test_train spot.test_judgment
features=spot/features
if [[ $# == 4 ]]; then
    python3 -m spot.source "$3" "$target/archives.csv" spot/archives.csv
    cmp "$target/archives.csv" spot/archives.csv
    python3 -m spot.build "$2" "$3" "$target/archives.csv" "$target/features"
    diff -qr spot/features "$target/features"
    features="$target/features"
fi
python3 -m spot.train "$features" "$target/locked"
diff -qr spot/locked "$target/locked"
python3 -m spot.guard "$features" "$target/locked" "$target/guard.json"
cmp spot/guard.json "$target/guard.json"
python3 -m spot.score "$target/locked" "$target/results"
diff -qr spot/results "$target/results"
if [[ $# == 4 ]]; then
    python3 -m spot.verify "$2" "$3" "$4" "$target/check.json"
    cmp "$target/check.json" spot/check.json
fi
printf '%s\n' 'RG05 replay matches the locked historical evidence.'
