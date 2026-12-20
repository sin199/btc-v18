#!/bin/sh
set -eu
cd "$(dirname "$0")"
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1
d=$(mktemp -d)
for f in INPUTS PRICES FROZEN RESULTS WINTER FOLLOW VERIFY; do
    sha256sum --quiet -c "$f.sha256"
done
python -B prior.py "$d/prior.csv"
cmp prior.csv "$d/prior.csv"
python -B train.py "$d/frozen"
diff -qr frozen "$d/frozen"
python -B score.py "$d/results"
diff -qr results "$d/results"
python -B sweep.py "$d/follow"
diff -qr follow "$d/follow"
python -B verify.py "$d/checks.csv"
cmp checks.csv "$d/checks.csv"
echo PASS
