#!/bin/sh
# Replay FA05 and the one-year coverage audit. Only the prevalidated month cache is needed.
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
python -B test_clocks.py
python -B received.py "$cache/raw" "$d/received.csv"
diff -q received.csv "$d/received.csv"
python -B received_report.py "$cache/raw" "$d/received_result"
diff -rq received_result "$d/received_result"
python -B check_received.py "$cache/raw" "$d/received-check.json"
diff -q received-check.json "$d/received-check.json"
python -B quality.py "$d/quality"
diff -rq quality "$d/quality"
echo 'OK received.csv received_result received-check.json quality'
