#!/usr/bin/env bash
# Run from any directory. Use a dedicated public-data cache and a NEW output directory.
set -euo pipefail
if (( $# != 2 )); then
    echo 'Usage: bash replay.sh /path/to/cache /path/to/new-output' >&2
    exit 2
fi
cache=$(realpath -m "$1")
result=$(realpath -m "$2")
cd "$(dirname "$0")"
root=$(pwd)
mkdir -p "$cache"
mkdir "$result"
mkdir "$result"/{audit,phase,depth}
d="$result/derived"
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 MKL_NUM_THREADS=1 PYTHONDONTWRITEBYTECODE=1
run_python() {
    python3 -B -W error "$@"
}
compare_copy() {
    diff -qr "$1" "$2"
}
for manifest in *.sha256; do sha256sum -c --quiet "$manifest"; done
run_python -m unittest test_before test_after depth.test_depth
run_python market.py fetch "$cache/raw"
run_python market.py index "$cache/raw" "$result/sources.csv"
compare_copy sources.csv "$result/sources.csv"
run_python check_inputs.py "$cache/raw" "$result/archives.json"
compare_copy archives.json "$result/archives.json"
run_python daily.py "$cache/daily" "$result/daily.csv"
compare_copy daily.csv "$result/daily.csv"
run_python inputs.py "$cache/raw" "$d"
run_python extended.py "$cache/raw" "$d"
compare_copy calendar.csv.gz "$d/calendar.csv.gz"
compare_copy coverage.csv "$d/coverage.csv"
(cd "$d" && sha256sum -c "$root/feature.digest" "$root/extended.digest")
run_python audit_inputs.py "$cache/raw" "$d" "$result/audit/features.json"
run_python fit.py "$cache/raw" "$d" "$result/fits"
run_python rank.py "$d" "$result/fits" "$result/locked"
compare_copy fits "$result/fits"
compare_copy locked "$result/locked"
run_python observe.py "$cache/raw" "$result/locked" "$result/observed"
compare_copy observed "$result/observed"
run_python score.py "$result/locked" "$result/observed" "$result/tables"
run_python uncertainty.py "$result/locked" "$result/observed" "$result/tables"
run_python missed.py "$result/locked" "$result/observed" "$d/calendar.csv.gz" "$result/tables"
compare_copy tables "$result/tables"
run_python audit_models.py "$cache/raw" "$d" "$result/fits" "$result/locked" "$result/audit"
run_python audit_results.py "$cache/raw" "$result/locked" "$result/observed" "$result/tables" "$result/audit/results.json"
compare_copy audit "$result/audit"
echo 'RG01 verified'
run_python -m phase.predict "$cache/raw" "$d" "$result/phase/locked"
compare_copy phase/locked "$result/phase/locked"
run_python -m phase.evaluate "$cache/raw" "$result/phase/locked" "$result/phase/results"
compare_copy phase/results "$result/phase/results"
run_python -m phase.verify "$cache/raw" "$d" "$result/phase/locked" "$result/phase/results" "$result/phase/check.json"
compare_copy phase/check.json "$result/phase/check.json"
echo 'RG02 verified'
run_python -m depth.acquire "$cache/book" "$result/depth/sources.csv" depth/sources.csv
compare_copy depth/sources.csv "$result/depth/sources.csv"
run_python -m depth.parse "$cache/book" "$result/depth/sources.csv" "$d" "$result/depth/inputs"
compare_copy depth/inputs "$result/depth/inputs"
run_python -m depth.audit_book "$cache/book" "$result/depth/sources.csv" "$result/depth/inputs" "$d" "$result/depth/book_check.json"
compare_copy depth/book_check.json "$result/depth/book_check.json"
run_python -m depth.predict "$cache/raw" "$d" "$result/depth/inputs" "$result/depth/locked"
compare_copy depth/locked "$result/depth/locked"
run_python -m depth.evaluate "$result/depth/locked" "$result/depth/results"
compare_copy depth/results "$result/depth/results"
run_python -m depth.verify "$cache/raw" "$d" "$result/depth/locked" "$result/depth/results" "$result/depth/check.json"
compare_copy depth/check.json "$result/depth/check.json"
echo 'RG03 verified'
echo 'All three runs and independent checks match the published files.'
