#!/usr/bin/env bash
# Rebuild and compare the lower-frequency diagnostic and static publication from a core replay.
set -euo pipefail
umask 077
if [[ $# != 2 ]]; then
    echo 'Use bash quarter_flow/supplement.sh CORE_REPLAY NEW_OUTPUT' >&2
    exit 2
fi
core=$(realpath -e -- "$1")
out=$(realpath -m -- "$2")
cd -- "$(dirname -- "$0")/.."
repo=$(git rev-parse --show-toplevel 2>/dev/null || pwd -P)
if [[ -e "$out" || -L "$out" || "$out/" == "$repo/"* || "$out/" == "$core/"* ]]; then
    echo 'Use a new path outside the checkout and the first replay' >&2
    exit 2
fi
unset PYTHONOPTIMIZE PYTHONPATH
export PYTHONDONTWRITEBYTECODE=1 LC_ALL=C.UTF-8 TZ=UTC
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=2 MKL_NUM_THREADS=1 NUMEXPR_NUM_THREADS=1
export TMPDIR="$out/tmp" MPLCONFIGDIR="$out/mpl" XDG_CACHE_HOME="$out/xdg"
mkdir -p -- "$(dirname -- "$out")"
mkdir -- "$out" "$TMPDIR" "$MPLCONFIGDIR" "$XDG_CACHE_HOME" "$out/report"
d=quarter_flow
python -S -m quarter_flow.portable > "$out/check.log"
diff -qr -- "$core/lock" "$d/lock"
diff -qr -- "$core/limits" "$d/limits"
python -m quarter_flow.selectivity "$core/bars" "$core/flow" "$out/lock"
diff -qr -- "$out/lock" "$d/selective/lock"
python -m quarter_flow.focus "$out/results"
diff -qr -- "$out/results" "$d/selective/results"
python -m quarter_flow.audit_focus "$core/bars" "$core/flow" "$out/audit-focus.json"
cmp -- "$out/audit-focus.json" "$d/audit/audit-focus.json"
python -m quarter_flow.chart "$out/report/QF01.png"
python -m quarter_flow.book "$out/report/QF01.xlsx"
python -m quarter_flow.audit_book "$out/report" "$out/book-review.json"
cmp -- "$out/book-review.json" "$d/audit/book-review.json"
diff -qr -- "$out/report" "$d/report"
echo 'Reproduced the fixed sparse groups, 684 aggregates, interval endpoints and both static files.'
