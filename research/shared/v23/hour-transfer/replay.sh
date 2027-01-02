#!/usr/bin/env bash
# Linux. No network, deployments or exchange accounts. Only write a new directory.
set -euo pipefail
if [ "$#" -ne 5 ]; then
  echo "Usage: bash replay.sh BARS ARC ZIPROOT PAPER NEW_DIR" >&2
  exit 2
fi
export PYTHONDONTWRITEBYTECODE=1 OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 TZ=UTC
bars=$(realpath "$1")
arc=$(realpath "$2")
ziproot=$(realpath "$3")
paper=$(realpath "$4")
work=$(realpath -m "$5")
mkdir "$work"
export TMPDIR="$work"
cd "$(dirname "$0")"
for stage in INPUT MODEL SOURCE LOCK SCORER RESULTS REVIEW DIAG AUDIT \
             NATIVE-FIT NATIVE-LOCK NATIVE-SCORER NATIVE-RESULTS NATIVE-REVIEW; do
  sha256sum --quiet -c "$stage.sha256"
done
manifest=$PWD/PAPER.sha256
(cd "$paper" && sha256sum --quiet -c "$manifest")
python -B -m unittest test_transfer test_score test_diagnostic test_native
python -B source_check.py "$bars" "$ziproot" "$work/archive.csv"
cmp archive.csv "$work/archive.csv"
echo "74 public monthly tapes and checksums match"
out="$work/out"
python -B transfer.py "$bars" "$paper" "$out"
cmp out/locked.csv "$out/locked.csv"
python -B paper_metrics.py "$bars" "$paper" "$out"
python -B score.py "$bars" "$arc" "$paper" "$out"
diff -qr out "$out"
python -B check_external.py "$bars" "$paper" source "$out" "$work/external-check.json"
python -B check_paths.py "$bars" "$arc" "$out" "$work/price-check.json"
python -B check_stats.py "$out" "$arc/premium/market/waves.csv.gz" "$work/stats-check.json"
echo "LC11 forecasts, paper scores, delayed outcomes and intervals match"
python -B diagnostic.py "$bars" "$arc" "$paper" "$out" "$work/audit"
diff -qr audit "$work/audit"
python -B check_diagnostic.py "$bars" "$arc" "$out/locked.csv" "$work/audit" "$work/diagnostic-check.json"
python -B native_fit.py "$bars" "$arc" "$work/native"
cmp native/fit.csv "$work/native/fit.csv"
cmp native/predictions.csv "$work/native/predictions.csv"
python -B native_score.py "$arc" "$out" "$work/native"
diff -qr native "$work/native"
python -B check_native.py "$bars" "$arc" "$out" "$work/native" "$work/native-check.json"
for item in external price stats diagnostic native; do
  cmp "$item-check.json" "$work/$item-check.json"
done
echo "LC11 + LC11N replay OK. Matched diagnostics, 48 fits, all CSVs and five check reports."
