#!/bin/sh
# Use a dedicated cache outside the checkout. Start with repeat_minutes.sh CACHE/raw.
set -eu
export PYTHONDONTWRITEBYTECODE=1 OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 MKL_NUM_THREADS=1
cd "$(dirname "$0")"
cache=${1:?Pass the absolute path of the public data cache}
case "$cache" in /*) ;; *) echo "Use an absolute cache path" >&2; exit 2 ;; esac
test -d "$cache/raw"
d=$(mktemp -d)
echo "Results in $d"
python -B -c 'import sys;sys.exit(0 if __debug__ else 1)'
for file in *.sha256; do sha256sum --quiet -c "$file"; done
verify() {
    diff -rq "$1" "$d/$1"
    echo "OK $1"
}
python -B boundary.py "$cache/individual" "$d/boundary"
verify boundary
python -B tape.py "$cache/ticks" "$d/tick_sources.csv" --workers 4 --archives "$cache/individual"
verify tick_sources.csv
python -B trapped.py "$cache/raw" "$cache/ticks" "$d/outside.csv"
verify outside.csv
python -B check_outside.py "$cache/ticks" "$cache/raw" "$d/outside-check.json"
verify outside-check.json
python -B check_samples.py "$cache/ticks" "$d/samples-check.json" --archives "$cache/individual"
verify samples-check.json
python -B receipt.py "$cache/raw" "$cache/ticks" "$d/arrival"
verify arrival
python -B receipt_report.py "$d/tick_stats"
verify tick_stats
python -B individual.py "$cache/fills" "$cache/individual" "$d/fill_sources.csv" 4
verify fill_sources.csv
python -B reconcile_full.py "$cache/raw" "$cache/ticks" "$cache/fills" "$d/reconciled"
verify reconciled
python -B raw_replay.py "$cache/raw" "$cache/fills" "$d/raw_result"
verify raw_result
python -B budget.py "$d/budget.csv"
verify budget.csv
python -B budget_report.py minute "$d/budget_min"
verify budget_min
python -B budget_report.py tick "$d/budget_ticks"
verify budget_ticks
python -B check_tape_full.py "$cache" "$d/tape-check.json"
verify tape-check.json
python -B check_results.py "$d/results-check.json"
verify results-check.json
