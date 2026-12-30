#!/usr/bin/env bash
# Offline from two authenticated data directories, no writes to the checkout.
set -euo pipefail
umask 077
if [ "$#" != 3 ]; then
    echo "Usage: bash replay.sh BARS ARCHIVE NEW_DIRECTORY" >&2
    exit 2
fi
bars=$(realpath "$1")
arc=$(realpath "$2")
target=$(realpath -m "$3")
cd "$(dirname "$0")"
mkdir "$target"
export PYTHONDONTWRITEBYTECODE=1 OMP_NUM_THREADS=2 OPENBLAS_NUM_THREADS=1
export NUMEXPR_NUM_THREADS=1 MKL_NUM_THREADS=1 TZ=UTC TMPDIR="$target"
unset PYTHONOPTIMIZE PYTHONPATH
for pin in *.sha256; do sha256sum --quiet -c "$pin"; done
python -B -m unittest test_fit test_boundary
out="$target/out"
python -B fit.py "$bars" "$arc" "$out"
diff out/fit.csv "$out/fit.csv"
diff out/calls.csv "$out/calls.csv"
python -B evaluate.py "$bars" "$arc" "$out"
diff -qr out "$out"
python -B check_fit.py "$bars" "$arc" "$out" >"$target/refit.json"
python -B check_paths.py "$bars" "$arc" "$out" >"$target/audit.json"
diff checks/refit.json "$target/refit.json"
diff checks/audit.json "$target/audit.json"
python -B attribution.py "$arc" "$out" "$target/split"
diff -qr split "$target/split"
echo 'LC01 offline replay matched.'
