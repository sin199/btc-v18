#!/usr/bin/env bash
# Launch from research/shared/direction-regimes in a fresh checkout. All outputs stay outside the repo.
set -euo pipefail
export PYTHONDONTWRITEBYTECODE=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1 OMP_NUM_THREADS=2
export NUMEXPR_NUM_THREADS=1 TZ=UTC LC_ALL=C.UTF-8
m=receipt_path
[[ -f "$m/OUTPUT.sha256" && ( $# == 0 || ( $# == 1 && ( $1 == --public || $1 == --examples ) ) ) ]] || {
  echo "Use bash receipt_path/replay.sh [--examples|--public] in direction-regimes" >&2
  exit 2
}
run=$(mktemp -d)
echo "Writing to $run"
export MPLCONFIGDIR="$run/mpl"
(cd "$m"; sha256sum --quiet -c ./*.sha256)
python3 -S -m receipt_path.schedule "$run/lock"
diff -rq "$m/lock" "$run/lock"
python3 -S -m receipt_path.offline
g++ -std=c++17 -O3 -Wall -Wextra -Werror "$m/slices.cpp" -o "$run/slices"
python3 -m receipt_path.test_source "$run/slices"
python3 -m receipt_path.test_path
python3 -m receipt_path.test_caps
if [[ ${1:-} == --public ]]; then
    python3 -m receipt_path.archive "$run/slices" "$run/raw" --jobs 3
    python3 -m receipt_path.bundle "$run/raw" "$run/market"
    diff -rq "$m/market" "$run/market"
fi
python3 -m receipt_path.expiry "$run/expiry.csv"
cmp "$m/expiry.csv" "$run/expiry.csv"
python3 -m receipt_path.path "$run/sweep"
diff -rq "$m/sweep" "$run/sweep"
python3 -m receipt_path.grade "$run/sweep" "$run/results"
diff -rq "$m/results" "$run/results"
python3 -m receipt_path.caps "$run/sweep" "$run/limits"
diff -rq "$m/limits" "$run/limits"
python3 -m receipt_path.check_grid "$run/sweep" "$run/grid.json"
python3 -m receipt_path.check_result "$run/sweep" "$run/results" "$run/results.json"
python3 -m receipt_path.check_caps "$run/sweep" "$run/limits" "$run/limits.json"
for key in grid results limits; do cmp "$m/verify/$key.json" "$run/$key.json"; done
python3 -m receipt_path.check_samples "$m/verify/samples.json"
python3 -S -m receipt_path.interpret "$run/notes"
diff -rq "$m/notes" "$run/notes"
if [[ ${1:-} == --examples || ${1:-} == --public ]]; then
    python3 -S -m receipt_path.sample --public > "$run/samples.json"
    cmp "$m/verify/samples.json" "$run/samples.json"
fi
if [[ ${1:-} == --public ]]; then
    python3 -m receipt_path.audit_source "$run/raw" "$run/source.json"
    python3 -m receipt_path.monthly "$run/raw" "$run/months" "$run/monthly.json"
    for key in source monthly; do cmp "$m/verify/$key.json" "$run/$key.json"; done
fi
python3 -m receipt_path.workbook "$run/report"
for file in btc-receipt.xlsx workbook.json; do cmp "$m/report/$file" "$run/report/$file"; done
if [[ -r /usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc && -r /usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc ]]; then
    python3 -m receipt_path.figure "$run/report/btc-receipt.png"
    cmp "$m/report/btc-receipt.png" "$run/report/btc-receipt.png"
else
    echo "Noto Sans CJK is absent. Skipped PNG rendering only."
fi
echo "PASS paired clocks, costs, coverage, robust limits and workbook"
