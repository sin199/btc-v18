#!/usr/bin/env bash
# LC07, offline Linux run. Inputs and research evidence are read-only.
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
for stage in INPUT MODEL LOCK SCORER RESULTS REVIEW RANK GATE SOURCE; do
  sha256sum --quiet -c "$stage.sha256"
done
python -B -m unittest test_train test_score test_rank
python -B source_check.py "$bars" "$ziproot" "$work/archive.csv"
cmp archive.csv "$work/archive.csv"
python -B predict.py "$bars" "$arc" "$dest"
for file in calls grid fit count_audit; do cmp "out/$file.csv" "$dest/$file.csv"; done
fit_args=("$bars" "$arc" source/lc05_calls.csv source/lc06_calls.csv "$dest/calls.csv")
python -B check_fit.py "${fit_args[@]}" "$work/fit-check.json"
python -B sensitivity.py "$bars" "$arc" "$dest" "$work/audit"
diff -qr audit "$work/audit"
python -B check_audit.py "${fit_args[@]}" "$work/audit/calls.csv" "$work/audit-check.json"
python -B score.py "$bars" "$arc" "$dest"
diff -qr out "$dest"
python -B check_paths.py "$bars" "$arc" source/lc06_calls.csv "$dest/calls.csv" "$dest/paths.csv" "$dest/waves.csv" "$work/price-check.json"
python -B check_stats.py "$dest" "$work/stats-check.json"
python -B rank.py "$dest" "$work/rank.csv"
cmp rank.csv "$work/rank.csv"
python -B check_rank.py "$dest" "$work/rank.csv" "$work/rank-check.json"
python -B draft.py "$dest" "$work/draft"
python -B ../workflow/gate.py --draft "$work/draft" > "$work/gate-check.json"
python -B challenge.py "$work/draft" "$work/challenge-check.json"
for check in fit audit price stats rank gate challenge; do
  cmp "$check-check.json" "$work/$check-check.json"
done
echo "LC07 replay OK: 50 zip checks, all CSVs, five verifier reports, V23 gate and six negative controls reproduced."
