#!/usr/bin/env bash
# Usage: bash replay.sh BARS ARC NEW_DIRECTORY
set -euo pipefail
if [ "$#" -ne 3 ]; then echo "Need BARS ARC NEW_DIRECTORY" >&2; exit 2; fi
export PYTHONDONTWRITEBYTECODE=1 TZ=UTC OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1
bars=$(realpath "$1")
arc=$(realpath "$2")
target=$(realpath -m "$3")
mkdir "$target"
cd "$(dirname "$0")"
for f in MODEL SCORER LOCK RESULTS VERIFY DIAGNOSTICS; do
  sha256sum --quiet -c "$f.sha256"
done
python -B -m unittest test_predict test_score
dest="$target/out"
python -B predict.py "$bars" "$arc" "$dest"
for f in calls grid fit; do cmp "out/$f.csv" "$dest/$f.csv"; done
python -B verify_fit.py "$bars" "$arc" "$dest/calls.csv" "$target/fit-check.json"
python -B score.py "$bars" "$arc" "$dest"
python -B verify_paths.py "$bars" "$arc" "$dest/calls.csv" "$dest/paths.csv" "$dest/waves.csv" "$target/path-check.json"
python -B verify_stats.py "$dest" "$target/stats-check.json"
python -B attrition.py "$dest"
python -B receipt_split.py "$bars" "$arc" "$dest"
diff -qr out "$dest"
for f in fit path stats; do cmp "$f-check.json" "$target/$f-check.json"; done
echo "LC04 replay OK: all locked data, results, diagnostics and three independent checks match."
