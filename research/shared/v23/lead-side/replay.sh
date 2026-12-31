#!/usr/bin/env bash
# Compare the complete replay to every locked table without changing the checkout.
set -euo pipefail
umask 077
test "$#" = 3 || { echo 'Usage: bash replay.sh BARS ARC NEW_DIRECTORY' >&2; exit 2; }
bars=$(realpath "$1")
arc=$(realpath "$2")
dest=$(realpath -m "$3")
cd "$(dirname "$0")"
mkdir "$dest"
export TMPDIR="$dest" OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=2 MKL_NUM_THREADS=1 NUMEXPR_NUM_THREADS=1 TZ=UTC
unset PYTHONOPTIMIZE PYTHONPATH
for pin in *.sha256; do sha256sum --quiet -c "$pin"; done
python -B -m unittest test_fit test_score
python -B fit.py "$bars" "$arc" "$dest/out"
python -B score.py "$bars" "$arc" "$dest/out"
diff -qr out "$dest/out"
python -B verify.py "$bars" "$arc" "$dest/out" "$dest/checks.json"
diff checks.json "$dest/checks.json"
python -B limits.py "$dest/out" "$dest/limits.csv"
diff limits.csv "$dest/limits.csv"
python -B workbook.py "$dest/out" "$dest/V23-LC02.xlsx"
echo 'LC02 matched the reference tables and passed workbook readback.'
