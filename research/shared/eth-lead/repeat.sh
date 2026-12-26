#!/bin/sh
# Run from the directory that holds this file. Leave the reconstruction for inspection.
set -eu
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 MKL_NUM_THREADS=1 PYTHONDONTWRITEBYTECODE=1
cache=${1:?Provide a cache directory outside the checkout}
d=$(mktemp -d)
echo "Reconstruction in $d"
python -B -c 'import sys; sys.exit(0 if __debug__ else "Disable Python optimization")'
for f in *.sha256
do
    sha256sum --quiet -c "$f"
done
python -B test_edges.py
python -B archive.py "$cache" "$d/sources.csv"
diff -q sources.csv "$d/sources.csv"
python -B screen.py "$cache" "$d/locked"
diff -rq locked "$d/locked"
python -B value.py "$cache" "$d/results"
diff -rq results "$d/results"
python -B report.py "$d/stats"
python -B match.py "$cache" "$d/matched"
diff -q matched/pairs.csv "$d/matched/pairs.csv"
python -B compare.py "$cache" "$d/matched/scores"
python -B verify_selection.py "$cache" locked "$d/selection-check.json"
python -B verify_prices.py "$cache" locked/grid.csv.gz results/ledger.csv.gz "$d/price-check.json"
python -B verify_stats.py "$d/stats-check.json"
python -B verify_match.py "$cache" matched/pairs.csv "$d/match-check.json"
python -B verify_paired.py "$cache" "$d/paired-check.json"
for part in sources.csv locked results stats matched selection-check.json price-check.json stats-check.json match-check.json paired-check.json
do
    diff -rq "$part" "$d/$part"
    echo "OK $part"
done
