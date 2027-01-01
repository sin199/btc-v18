#!/usr/bin/env bash
# LC09. Linux, offline. Read-only inputs and evidence. Require a new output directory.
set -euo pipefail
if [ "$#" -ne 4 ]; then echo "Usage: bash replay.sh BARS ARC ZIPROOT NEW_DIR" >&2; exit 2; fi
export PYTHONDONTWRITEBYTECODE=1 OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 TZ=UTC
bars=$(realpath "$1")
arc=$(realpath "$2")
ziproot=$(realpath "$3")
work=$(realpath -m "$4")
mkdir "$work"
dest="$work/out"
cd "$(dirname "$0")"
for stage in INPUT MODEL LOCK SCORER RESULTS REVIEW LIMIT GATE SOURCE TRACE; do
  sha256sum --quiet -c "$stage.sha256"
done
python -B -m unittest test_predict test_score test_limits
python -B source_check.py "$bars" "$ziproot" "$work/archive.csv"
cmp archive.csv "$work/archive.csv"
python -B predict.py "$bars" "$arc" "$dest"
for file in calls grid fit thresholds; do cmp "out/$file.csv" "$dest/$file.csv"; done
python -B check_fit.py "$bars" "$arc" source/lc05_calls.csv "$dest/calls.csv" "$work/fit-check.json"
python -B score.py "$bars" "$arc" "$dest"
diff -qr out "$dest"
python -B check_paths.py "$bars" "$arc" "$dest" "$work/price-check.json"
python -B check_stats.py "$dest" "$arc/premium/market/waves.csv.gz" "$work/stats-check.json"
python -B trace.py "$bars" "$arc" "$dest" "$work"
cmp readiness.csv "$work/readiness.csv"
python -B limits.py "$dest" "$work/audit"
diff -qr audit "$work/audit"
python -B check_limits.py "$dest" "$work/audit" "$work/limits-check.json"
python -B draft.py "$dest" "$work/draft"
python -B ../workflow/gate.py --draft "$work/draft" > "$work/gate-check.json"
python -B challenge.py "$work/draft" "$work/challenge-check.json"
for check in fit price stats limits gate challenge; do
  cmp "$check-check.json" "$work/$check-check.json"
done
echo "LC09 replay OK: 74 monthly archives, all CSVs, four verifier reports, V23 draft gate and six negative controls."
