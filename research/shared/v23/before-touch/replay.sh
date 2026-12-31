#!/usr/bin/env bash
# Separate output directory. Never overwrite the reviewed cases or input markets.
set -euo pipefail
if [ "$#" -ne 3 ]; then echo "Usage: bash replay.sh BARS ARC NEW_DIR" >&2; exit 2; fi
export PYTHONDONTWRITEBYTECODE=1 OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 TZ=UTC
bars=$(realpath "$1")
arc=$(realpath "$2")
work=$(realpath -m "$3")
mkdir "$work"
dest="$work/out"
cd "$(dirname "$0")"
for stage in MODEL LOCK SCORER RESULTS REVIEW MATCH; do
  sha256sum --quiet -c "$stage.sha256"
done
python -B -m unittest test_train test_score test_match
python -B predict.py "$bars" "$arc" "$dest"
for f in calls grid fit thresholds; do cmp "out/$f.csv" "$dest/$f.csv"; done
python -B check_fit.py "$bars" "$arc" "$dest/calls.csv" "$work/fit-check.json"
python -B score.py "$bars" "$arc" "$dest"
python -B check_paths.py "$bars" "$arc" "$dest/calls.csv" "$dest/paths.csv" "$dest/waves.csv" "$work/price-check.json"
python -B check_stats.py "$dest" "$work/stats-check.json"
python -B match.py "$bars" "$arc" "$dest"
diff -qr out "$dest"
for f in fit price stats; do cmp "$f-check.json" "$work/$f-check.json"; done
echo "LC05 replay OK: all forecasts, prices, diagnostics and independent reports matched."
