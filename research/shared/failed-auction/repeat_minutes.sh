#!/bin/sh
# Run from research/shared/failed-auction. Use a dedicated scratch cache outside Git.
set -eu
export PYTHONDONTWRITEBYTECODE=1 OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 MKL_NUM_THREADS=1
cache=${1:?Pass a public archive cache folder}
d=$(mktemp -d)
echo "Results in $d"
python -B -c 'import sys;sys.exit(0 if __debug__ else 1)'
for f in INPUTS MODELS LOCK INDEPENDENT PRICING PATHS REPORT TABLES TICKS ANCHOR TIMES TIMING-CODE TIMING REVIEW STRUCTURE
do
    sha256sum --quiet -c "$f.sha256"
done
python -B test_edges.py
python -B market.py fetch "$cache"
python -B market.py index "$cache" "$d/sources.csv"
diff -q sources.csv "$d/sources.csv"
python -B events.py "$cache" "$d/events.csv.gz"
python -B freeze.py "$cache" "$d/events.csv.gz" "$d/locked"
diff -rq locked "$d/locked"
python -B check_inputs.py "$cache" "$d/raw-check.json"
python -B check_decisions.py "$cache" "$d/events.csv.gz" "$d/decisions-check.json"
python -B price.py "$cache" "$d/valuation"
python -B daily.py "$cache" "$d/valuation/daily.csv"
diff -rq valuation "$d/valuation"
python -B report.py "$d/stats"
python -B anchor.py "$d/anchor"
diff -rq anchor "$d/anchor"
python -B timing.py "$cache" "$d/timing"
python -B check_prices.py "$cache" "$d/price-check.json"
python -B check_tables.py "$cache" "$d/tables-check.json"
for part in sources.csv locked raw-check.json decisions-check.json valuation stats anchor timing price-check.json tables-check.json
do
    diff -rq "$part" "$d/$part"
    echo "OK $part"
done
