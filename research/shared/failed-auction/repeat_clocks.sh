#!/bin/sh
# FA06 assumes the first 3 replay scripts have prepared CACHE/raw, CACHE/individual and CACHE/fills.
set -eu
export PYTHONDONTWRITEBYTECODE=1 OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 MKL_NUM_THREADS=1
cd "$(dirname "$0")"
cache=${1:?Pass the absolute path of the public data cache}
case "$cache" in /*) ;; *) echo "Use an absolute cache path" >&2; exit 2 ;; esac
test -d "$cache/raw"
test -d "$cache/fills"
d=$(mktemp -d)
echo "Results in $d"
python -B -c 'import sys;sys.exit(0 if __debug__ else 1)'
for file in *.sha256; do sha256sum --quiet -c "$file"; done
verify() {
    diff -rq "$1" "$d/$1"
    echo "OK $1"
}
python -B test_clocks.py
python -B clock_sources.py "$d/clock_minutes.csv"
verify clock_minutes.csv
python -B clock_sources.py "$cache" "$d/clock_sources.csv" 4
verify clock_sources.csv
python -B verify_clock_sources.py "$cache" "$d/clock-sources-check.json"
verify clock-sources-check.json
python -B clock_prices.py "$cache" "$d/clock_prices"
verify clock_prices
python -B clock_study.py "$d/clock_result"
verify clock_result
python -B check_clocks.py "$cache" "$d/clocks-check.json"
verify clocks-check.json
