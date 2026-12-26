#!/bin/sh
# Pass a new or previously verified cache outside the source tree.
set -eu
export OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1 OMP_NUM_THREADS=1 PYTHONDONTWRITEBYTECODE=1
cd "$(dirname "$0")"
cache=${1:?Provide an absolute public archive cache path}
case "$cache" in /*) ;; *) echo 'Please use an absolute path' >&2; exit 2 ;; esac
d=$(mktemp -d)
echo "Scratch results at $d"
for f in *.sha256; do sha256sum --quiet -c "$f"; done
compare() {
    diff -rq "$1" "$d/$1"
    echo "OK $1"
}
py() {
    python3 -B -W error "$@"
}
py -c 'import sys;sys.exit(0 if __debug__ else 1)'
py -m unittest test_pt test_path test_cross
py collect.py "$cache" "$d/extras.csv"
compare extras.csv
py prepare.py "$cache" "$d/extras.csv" "$d/grid"
diff -q inputs.json "$d/grid/inputs.json"
py check_inputs.py "$cache/raw" "$d/raw-check.json"
compare raw-check.json
py check_extras.py "$cache" "$d/grid" "$d/grid-check.json"
compare grid-check.json
py forecast.py fit "$cache" "$d/grid" "$d/models.json"
compare models.json
py forecast.py lock "$cache" "$d/grid" "$d/calls.csv.gz"
compare calls.csv.gz
py observe.py "$cache" "$d/observed"
compare observed
py score.py "$d/results"
compare results
py cross.py fit "$cache" "$d/grid" "$d/cross-models.json"
compare cross-models.json
py cross.py lock "$cache" "$d/grid" "$d/cross-calls.csv.gz"
compare cross-calls.csv.gz
py cross_score.py "$d/cross-results"
compare cross-results
py confirm.py "$cache" "$d/confirms.csv.gz"
compare confirms.csv.gz
py confirm_report.py "$cache" "$d/confirm-results"
compare confirm-results
py verify_calls.py "$cache" "$d/grid" "$d/calls-check.json"
compare calls-check.json
py verify_time.py "$cache" "$d/time-check.json"
compare time-check.json
py verify_tables.py "$d/tables-check.json"
compare tables-check.json
