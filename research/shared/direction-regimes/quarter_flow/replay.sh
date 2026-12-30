#!/usr/bin/env bash
# Regenerate the ledger, version stress, independent checks and mathematical ceilings.
# All user-supplied paths are outside the repository. The output path must be new.
set -euo pipefail
umask 077
if [[ $# != 2 ]]; then
    echo 'Use bash quarter_flow/replay.sh CACHE NEW_OUTPUT' >&2
    exit 2
fi
cache=$(realpath -m -- "$1")
out=$(realpath -m -- "$2")
cd -- "$(dirname -- "$0")/.."
repo=$(git rev-parse --show-toplevel 2>/dev/null || pwd -P)
for path in "$cache" "$out"; do
    case "$path/" in "$repo/"*|/) echo 'Use a path outside the checkout' >&2; exit 2;; esac
done
if [[ -e "$out" || -L "$out" || "$out/" == "$cache/"* || "$cache/" == "$out/"* ]]; then
    echo 'The output must be new and separate from the cache' >&2
    exit 2
fi
unset PYTHONOPTIMIZE PYTHONPATH
export PYTHONDONTWRITEBYTECODE=1 LC_ALL=C.UTF-8 TZ=UTC
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=2 MKL_NUM_THREADS=1 NUMEXPR_NUM_THREADS=1
export TMPDIR="$out/tmp" MPLCONFIGDIR="$out/mpl" XDG_CACHE_HOME="$out/xdg"
mkdir -p -- "$cache" "$(dirname -- "$out")"
mkdir -- "$out" "$TMPDIR" "$MPLCONFIGDIR" "$XDG_CACHE_HOME"
d=quarter_flow
b=$out/bars
g=$out/flow
m=$cache/months
c=$cache/quarters
t=$cache/tape
q=$cache/qtt
same() { diff -qr -- "$out/$1" "$2"; }
run() { local stage=$1; shift; python -m "quarter_flow.$stage" "$@"; }
echo '[1/9] Verify receipts, exact ceilings, tests and compilers'
python -S -m quarter_flow.portable "$out/portable.json"
same portable.json "$d/audit/portable.json"
python -m unittest discover -s "$d" -t .
g++ -std=c++17 -O3 margin_clock/check_prints.cpp -o "$out/decoder"
g++ -std=c++17 -O3 "$d/quarter_ticks.cpp" -o "$out/qdecode"
echo '[2/9] Check Binance history, public first prices and settlements'
python -m onset_clock.source "$m" "$b"
same bars/source.json onset_clock/months.json
same bars/settlements.csv onset_clock/settlements.csv
python -m margin_clock.audit_binance "$m" "$b" "$out/perp-audit.json"
same perp-audit.json "$d/inputs/perp-audit.json"
echo '[3/9] Rebuild the two quarterly feeds and all five-minute features'
run source "$c" "$out/quarters.csv"
same quarters.csv "$d/inputs/quarters.csv"
run flow "$c" "$b" "$g"
same flow/grid.json "$d/inputs/grid.json"
same flow/availability.csv "$d/inputs/availability.csv"
run audit_source "$c" "$b" "$g" "$out/price-input.json"
same price-input.json "$d/audit/price-input.json"
echo '[4/9] Verify candidate histories and model outputs before comparison'
run predict "$b" "$g" "$out/lock"
same lock "$d/lock"
run transfer "$b" "$g" "$out/transfer"
same transfer "$d/transfer"
run audit_predict "$b" "$g" "$out/forecast-audit.json"
same forecast-audit.json "$d/audit/forecast-audit.json"
echo '[5/9] Reprice all horizons, monthly tests and error attribution'
run receipts "$b" "$out/paths"
same paths "$d/paths"
run grade "$out/results"
same results "$d/results"
run diagnose "$out/reporting"
same reporting "$d/reporting"
run audit_market "$b" "$out/market-audit.json"
same market-audit.json "$d/audit/market-audit.json"
run audit_grade "$out/audit-grade.json"
same audit-grade.json "$d/audit/audit-grade.json"
run audit_events "$out/audit-events.json"
same audit-events.json "$d/audit/audit-events.json"
echo '[6/9] Public transaction order and matched volatility controls'
run bucket "$t" "$out/decoder" "$out/source"
same source "$d/source"
run precise "$b" "$t" "$out/exact"
same exact "$d/exact"
run audit_precise "$b" "$t" "$out/audit-precise.json"
same audit-precise.json "$d/audit/audit-precise.json"
run match "$b" "$g" "$out/pairs.csv"
same pairs.csv "$d/paired/pairs.csv"
run paired "$b" "$out/study"
same study "$d/paired/study"
run audit_pairs "$b" "$g" "$out/audit-pairs.json"
same audit-pairs.json "$d/audit/audit-pairs.json"
echo '[7/9] Stress the information cutoff at unchanged decision times'
run lag "$c" "$b" "$g" "$out/lag"
run stress "$out/lag/score.csv"
same lag "$d/lag"
run audit_lag "$c" "$b" "$g" "$out/lag-audit.json"
same lag-audit.json "$d/audit/lag-audit.json"
echo '[8/9] Recompute raw quarterly volume and refit, score only after agreement'
run recover "$c" "$q" "$out/qdecode" "$out/raw"
same raw "$d/raw"
run versions "$c" "$q" "$b" "$g" "$out/versions" "$out/variant.npy"
for f in age.csv slots.csv movement.csv training.csv models.json calls.csv; do
    same "versions/$f" "$d/versions/$f"
done
run version_score "$b" "$out/versions/scores"
same versions "$d/versions"
run audit_versions "$c" "$q" "$b" "$g" "$out/variant.npy" "$out/audit-versions.json"
same audit-versions.json "$d/audit/audit-versions.json"
echo '[9/9] Check all common-subset upper bounds against integer witnesses'
run capacity "$out/limits"
same limits "$d/limits"
python -S -m quarter_flow.portable
echo 'QF01 replay matched the archived study. Candidate failed its research gate.'
