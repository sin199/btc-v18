#!/usr/bin/env bash
# The first argument is the cache root of ../replay.sh. The second is the daily tape cache.
set -euo pipefail
if (( $# != 3 )); then
    echo 'Usage: bash tape/replay.sh PUBLIC_CACHE TAPE_CACHE NEW_OUTPUT' >&2
    exit 2
fi
raw=$(realpath "$1/raw")
cache=$(realpath -m "$2")
output=$(realpath -m "$3")
cd "$(dirname "$0")/.."
mkdir "$output"
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 MKL_NUM_THREADS=1 PYTHONDONTWRITEBYTECODE=1
run_module() {
    python3 -B -W error -m "$@"
}
for manifest in *.sha256; do sha256sum -c --quiet "$manifest"; done
run_module unittest tape.test_archive tape.test_fit tape.test_score tape.test_audit
run_module tape.source "$cache" "$output/sources.csv"
cmp tape/sources.csv "$output/sources.csv"
run_module tape.archive "$cache" "$output/sources.csv" "$output/archives.csv"
cmp tape/locked/archives.csv "$output/archives.csv"
run_module tape.windows "$cache" "$output/archives.csv" "$raw" "$output/prepared"
run_module tape.predict "$output/prepared" "$output/locked"
cp "$output/archives.csv" "$output/locked"
cp "$output/prepared/train.csv" "$output/prepared/inputs.csv" "$output/locked"
diff -qr tape/locked "$output/locked"
run_module tape.guard "$cache" "$raw" "$output/locked" "$output/guard.json"
cmp tape/guard.json "$output/guard.json"
run_module tape.score "$cache" "$raw" "$output/locked" "$output/results"
diff -qr tape/results "$output/results"
run_module tape.check "$cache" "$raw" "$output/locked" "$output/results" "$output/check.json"
cmp tape/check.json "$output/check.json"
echo 'RG04 archives, pre-cutoff labels, predictions, prices, comparisons and audits match.'
