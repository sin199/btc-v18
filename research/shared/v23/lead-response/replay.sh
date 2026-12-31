#!/usr/bin/env bash
set -euo pipefail
if [[ $# != 3 || "$1" != /* || "$2" != /* || "$3" != /* || -e "$3" ]]; then
  echo 'Usage: bash replay.sh /absolute/bars /absolute/direction-regimes /absolute/new-folder' >&2
  exit 1
fi
cd "$(dirname "$0")"
export PYTHONDONTWRITEBYTECODE=1 TZ=UTC OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 MKL_NUM_THREADS=1 NUMEXPR_NUM_THREADS=1
unset PYTHONOPTIMIZE
bars=$1
arc=$2
target=$3
mkdir "$target"
sha256sum -c INPUT.sha256 MODEL.sha256 LOCK.sha256 SCORER.sha256 RESULT.sha256 REVIEW.sha256 POST.sha256
python -B test_predict.py
python -B predict.py "$bars" "$arc" "$target/out"
python -B reprice.py "$bars" "$arc" "$target/out"
python -B decompose.py "$target/out"
for f in out/*.csv out/*.npz; do cmp "$f" "$target/$f"; done
python -B verify_fit.py "$bars" "$arc" "$target/out" "$target/check-model.json"
python -B verify_score.py "$bars" "$arc" "$target/out" "$target/check-score.json"
python -B verify_pairs.py "$target/out" "$target/check-pairs.json"
for f in check-*.json; do cmp "$f" "$target/$f"; done
echo "PASS LC03 model, all CSVs, neighbor times and independent verifications"
