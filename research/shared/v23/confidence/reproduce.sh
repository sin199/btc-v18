#!/bin/sh
# Run inside a research checkout. Never invokes a collector, server or trade interface.
set -eu
cd "$(dirname "$0")"
[ "$#" -eq 1 ] || { echo 'Usage: sh reproduce.sh /path/to/new-output' >&2; exit 2; }
export PYTHONDONTWRITEBYTECODE=1 OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 MKL_NUM_THREADS=1 NUMEXPR_NUM_THREADS=1
printf '%s  %s\n' ba573bf9a764ace1569edb0ce4d21105e01b8700d24391dbe518ad4d786887b8 OBSERVE.sha256 | sha256sum -c -
sha256sum -c --quiet OBSERVE.sha256
python -S -B verify_window.py
mkdir -- "$1"
out=$(cd "$1" && pwd)
f="$out/folds"
python -B - <<'PY'
import sys,numpy,pandas,scipy,sklearn
print(sys.version.split()[0],numpy.__version__,pandas.__version__,scipy.__version__,sklearn.__version__)
PY
node --version
printf '%s  %s\n' 744d58ed14a6b9b4fa9eceb77dc711eec27a3cb0b6b9413b57545b3b460002bc inputs/early/archive.json \
  2ff57908597426aff6c2d8d6085df7b0a085bc6446f646541834f3f35dacd524 inputs/early/bars.csv.gz \
  9138b987195cc5e7bd1e14ccdd20131feb9f7f80932ac44882dd39ba2a5ed121 transfer/coverage.json | sha256sum -c -
python -B -m unittest discover -s . -p 'test_*.py'
python -B walk.py development okx "$f"
python -B select_rules.py "$f" "$out/weights"
diff -qr weights "$out/weights"
python -B walk.py year okx "$f" --selection "$out/weights/selection.json"
for venue in okx bn; do
  for period in hold90 recent; do
    python -B walk.py "$period" "$venue" "$f" --selection "$out/weights/selection.json"
  done
done
python -B review.py "$f" "$out/results" "$out/weights" "$out/reference"
for sample in okx-year okx-hold90 okx-recent bn-hold90 bn-recent; do
  diff -qr "results/$sample" "$out/results/$sample"
done
diff -qr reference "$out/reference"
python -B opportunity.py "$out/q1weights"
diff -qr q1weights "$out/q1weights"
for stage in okx bn pack; do
  python -B q1_review.py "$f" "$out/q1results" "$stage"
done
diff -qr q1results "$out/q1results"
python -B calibration.py "$f" "$out/bands.json"
cmp bands.json "$out/bands.json"
python -B windows.py "$out/windows.json"
cmp windows.json "$out/windows.json"
python -B frequency.py "$out/overlap.json"
cmp overlap.json "$out/overlap.json"
python -B agreement.py "$out/agreement.json"
cmp agreement.json "$out/agreement.json"
python -B sensitivity.py "$out/impact"
diff -qr impact "$out/impact"
python -B availability.py inputs/early "$f" "$out/transfer"
diff -qr transfer "$out/transfer"
python -B test_cross.py "$f"
python -B test_q1.py "$f" okx
python -B test_q1.py "$f" bn
python -B build_study.py "$out/study.html"
cmp results/study.html "$out/study.html"
node test_study.mjs "$out/study.html"
node test_field_display.mjs "$out/study.html"
(
  cd ../supervised
  node test_c1_live.mjs
  node test_guard_ledger.mjs
  node test_market.mjs
  node --experimental-vm-modules test_live.mjs
  python -B test_direction.py
  python -B test_d6.py
  python -B test_local_live.py
  python -B test_observe.py
)
printf '%s\n' 'Verified sealed observations and ranks, historical models, walks, entries, costs, bands, earlier windows and local study.'
