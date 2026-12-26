#!/bin/sh
# Run from this study directory. The referenced public Git objects must be available.
set -eu
export PYTHONDONTWRITEBYTECODE=1
git cat-file -e '27b78ff0cdd96c8bc84a92fe9af68a216c65b207^{commit}'
for f in *.sha256; do sha256sum -c --quiet "$f"; done
d=$(mktemp -d)
echo "Offline outputs in $d"
python -B test_arrival.py
python -B freeze.py "$d/frozen.csv"
python -B replay.py "$d/model-check.json"
python -B measure.py "$d/results"
python -B audit.py "$d/price-check.json"
python -B confirm.py "$d/confirmation"
python -B check_confirm.py "$d/confirmation-check.json"
for f in frozen.csv model-check.json results price-check.json confirmation confirmation-check.json; do
    diff -rq "$f" "$d/$f"
    echo "OK $f"
done
