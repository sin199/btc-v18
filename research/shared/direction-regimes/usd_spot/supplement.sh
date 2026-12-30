#!/usr/bin/env bash
# Requires a completed replay.sh run. CACHE and all generated data live outside direction-regimes.
set -euo pipefail
umask 077
if [[ $# != 3 || ! -f usd_spot/PLAN.md ]]; then
    echo "From direction-regimes run bash usd_spot/supplement.sh CACHE COMPLETED_REPLAY NEW_OUTPUT" >&2
    exit 2
fi
cache=$(realpath -e -- "$1")
base=$(realpath -e -- "$2")
out=$(realpath -m -- "$3")
for path in "$cache" "$base" "$out"; do
    case "$path/" in "$(pwd -P)/"*) echo "Use external storage" >&2; exit 2;; esac
done
if [[ -e $out || -L $out || ! -f $base/bars/perp.npy ]]; then
    echo "Expected completed replay and separate new directory" >&2
    exit 2
fi
unset PYTHONOPTIMIZE PYTHONPATH
export PYTHONDONTWRITEBYTECODE=1 LC_ALL=C.UTF-8 TZ=UTC
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=2 MKL_NUM_THREADS=1 NUMEXPR_NUM_THREADS=1
export TMPDIR="$out/tmp" MPLCONFIGDIR="$out/mpl"
mkdir -p -- "$(dirname -- "$out")"
mkdir -- "$out" "$TMPDIR" "$MPLCONFIGDIR"
d=usd_spot
q=$d/pulse/precision
module=usd_spot.pulse.precision
python -S -m usd_spot.quick --digests
python -S -m "$module.audit" > "$out/portable.json"
cmp "$out/portable.json" "$q/portable.json"
python -m "$module.requests" "$out/bins.csv"
cmp "$out/bins.csv" "$q/bins.csv"
g++ -std=c++17 -O3 -Wall -Wextra -Werror margin_clock/check_prints.cpp -o "$out/decoder"
python -m "$module.extract" "$cache/precision" "$out/decoder" "$out/source" --mirrors "$cache/days" --jobs "${JOBS:-1}"
diff -qr "$out/source" "$q/source"
python -m "$module.measure" "$base/bars" "$cache/precision" "$out/results"
diff -qr "$out/results" "$q/results"
python -m "$module.audit" "$base/bars" "$cache/precision" > "$out/market.json"
cmp "$out/market.json" "$q/market.json"
python -m usd_spot.report "$out/report"
python -m usd_spot.review_report "$out/report" > "$out/report.json"
cmp "$out/report.json" "$d/verify/report.json"
echo "PASS: public tape checks, early direction, event overlap and report content"
