#!/bin/sh
set -eu
cd "$(dirname "$0")"
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1
for f in INPUTS FROZEN RESULTS CANDLES MINUTE RATE AUDIT; do
    sha256sum --quiet -c "$f.sha256"
done
d=$(mktemp -d)
python -B first.py "$d/frozen"
diff -qr frozen "$d/frozen"
python -B score.py "$d/results"
diff -qr results "$d/results"
python -B minute.py "$d/refined"
diff -qr refined "$d/refined"
python -B rate.py "$d/frequency"
diff -qr frequency "$d/frequency"
python -B audit.py "$d/checks.csv"
cmp checks.csv "$d/checks.csv"
echo "PASS"
