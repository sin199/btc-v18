#!/usr/bin/env bash
# Write only in a new directory. No network, no overwrite of frozen files.
set -euo pipefail
if [ "$#" -ne 3 ]; then echo "Usage: bash replay.sh BARS ARC NEW_DIR" >&2; exit 2; fi
export PYTHONDONTWRITEBYTECODE=1 OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 TZ=UTC
bars=$(realpath "$1")
arc=$(realpath "$2")
work=$(realpath -m "$3")
mkdir "$work"
dest="$work/out"
cd "$(dirname "$0")"
for stage in INPUT MODEL LOCK SCORER RESULTS REVIEW EXTENSION CHALLENGE; do
  sha256sum --quiet -c "$stage.sha256"
done
python -B -m unittest test_train test_score test_vote
python -B predict.py "$bars" "$arc" "$dest"
for file in calls grid fit; do cmp "out/$file.csv" "$dest/$file.csv"; done
python -B check_fit.py "$bars" "$arc" source/lc05_calls.csv "$dest/calls.csv" "$work/fit-check.json"
python -B score.py "$bars" "$arc" "$dest"
diff -qr out "$dest"
python -B check_paths.py "$bars" "$arc" "$dest/calls.csv" "$dest/paths.csv" "$dest/waves.csv" "$work/price-check.json"
python -B check_stats.py "$dest" "$work/stats-check.json"
python -B vote.py "$dest" "$work/vote.csv"
cmp vote.csv "$work/vote.csv"
python -B check_vote.py "$dest" "$work/vote.csv" "$work/vote-check.json"
python -B draft.py "$dest" "$work/draft"
python -B ../workflow/gate.py --draft "$work/draft" > "$work/gate-check.json"
python -B challenge.py "$work/draft" "$work/challenge-check.json"
for check in fit price stats vote gate challenge; do
  cmp "$check-check.json" "$work/$check-check.json"
done
echo "LC06 replay OK: all CSVs, bounds, four independent verifiers, draft gate and six faults matched."
