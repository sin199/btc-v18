#!/usr/bin/env bash
# From research/shared/direction-regimes, with the parent experiment's dependencies.
set -euo pipefail
[[ -f margin_swap/REVIEW.sha256 && $# -le 1 ]] || { echo 'expected direction-regimes and optionally a monthly cache'; exit 2; }
export PYTHONDONTWRITEBYTECODE=1 OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=2 TZ=UTC LC_ALL=C.UTF-8
scratch=$(mktemp -d)
echo "New results $scratch"
m=margin_swap
(cd "$m" && sha256sum --quiet -c ./*.sha256)
python3 -S -m margin_swap.timeline "$scratch/choices.csv"
python3 -S -m margin_swap.verify_clock "$scratch/choices.csv" "$scratch/clock.json"
cmp "$scratch/choices.csv" "$m/choices.csv"
cmp "$scratch/clock.json" "$m/clock.json"
if [[ $# == 1 ]]; then
    python3 -S -m margin_swap.barriers "$1" "$scratch/masks.csv"
    cmp "$scratch/masks.csv" "$m/masks.csv"
fi
python3 -m margin_swap.evaluate "$scratch/results"
diff -rq "$scratch/results" "$m/results"
python3 -m margin_swap.review_result "$scratch/results" "$scratch/verified.json"
cmp "$scratch/verified.json" "$m/verified.json"
python3 -S -m margin_swap.overlap "$scratch/overlap.json"
cmp "$scratch/overlap.json" "$m/overlap.json"
python3 -m margin_swap.publish "$scratch/report"
diff -rq "$scratch/report" "$m/report"
echo 'PASS paired schedules, readback and reproduction'
