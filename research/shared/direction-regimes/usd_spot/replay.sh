#!/usr/bin/env bash
# From direction-regimes. Outputs are never written into the source tree.
set -euo pipefail
umask 077
if [[ $# != 2 || ! -f usd_spot/PLAN.md ]]; then
    echo "From direction-regimes run bash usd_spot/replay.sh CACHE NEW_OUTPUT" >&2
    exit 2
fi
cache=$(realpath -m -- "$1")
out=$(realpath -m -- "$2")
for path in "$cache" "$out"; do
    case "$path/" in "$(pwd -P)/"*) echo "Use storage outside direction-regimes" >&2; exit 2;; esac
done
if [[ -e $out || -L $out || $out == "$cache" ]]; then
    echo "Use a separate, new output path" >&2
    exit 2
fi
unset PYTHONOPTIMIZE PYTHONPATH
export PYTHONDONTWRITEBYTECODE=1 LC_ALL=C.UTF-8 TZ=UTC
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=2 MKL_NUM_THREADS=1 NUMEXPR_NUM_THREADS=1
export TMPDIR="$out/tmp" MPLCONFIGDIR="$out/mpl"
mkdir -p -- "$cache" "$(dirname -- "$out")"
mkdir -- "$out" "$TMPDIR" "$MPLCONFIGDIR"
d=usd_spot
p=$d/pulse
same() { diff -qr -- "$out/$1" "$2"; }
echo "[1/8] Check frozen inputs and unit tests"
python -S -m usd_spot.quick --digests
python -m unittest discover -s usd_spot -t .
echo "[2/8] Market months, settlement times and daily first-trade hashes"
python -m onset_clock.source "$cache/months" "$out/bars"
same bars/source.json onset_clock/months.json
same bars/settlements.csv onset_clock/settlements.csv
python -m margin_clock.audit_binance "$cache/months" "$out/bars" "$out/verify-months.json"
same verify-months.json "$d/verify/verify-months.json"
echo "[3/8] Positions and USD spot sources"
python -m margin_clock.history "$cache/bitfinex" "$out/margin" --pins margin_clock/sources/pages.csv
same margin/summary.json margin_clock/sources/summary.json
python -m margin_clock.audit_positions "$cache/bitfinex" "$out/margin" "$out/verify-margin"
same verify-margin/check.json "$d/verify/positions.json"
python -m usd_spot.feed fetch "$cache/raw"
python -m usd_spot.feed build "$cache/raw" "$out/archive"
for file in feed.json pages.csv; do same "archive/$file" "$d/source/$file"; done
echo "[4/8] Original clocks, 108 heads, alternate refit and minute alignment"
python -m usd_spot.forecast "$out/bars" "$out/margin" "$out/archive" "$out/lock"
same lock "$d/lock"
python -m usd_spot.audit_fit "$out/bars" "$out/margin" "$cache/months" "$cache/raw" "$out/lock" "$out/model-check.json"
same model-check.json "$d/verify/model-check.json"
python -m usd_spot.minute fetch "$cache/probe"
python -m usd_spot.minute audit "$cache/probe" "$out/lock" "$out/minute"
same minute "$d/minute"
python -m usd_spot.availability "$out/availability.csv"
same availability.csv "$d/verify/availability.csv"
echo "[5/8] Original scores, receipt paths and retrospective upper bounds"
python -m usd_spot.grade "$out/results"
same results "$d/results"
python -m usd_spot.lag "$out/lag"
same lag "$d/lag"
python -m usd_spot.audit_results "$out/scoring.json"
same scoring.json "$d/verify/scoring.json"
python -m usd_spot.frontier "$out/bounds"
same bounds "$d/bounds"
python -S -m usd_spot.screen --demo > "$out/screen.json"
same screen.json "$d/verify/screen.json"
echo "[6/8] Direction diversity and new timestamps"
python -m usd_spot.support "$out/bars" "$out/margin" "$out/archive" "$out/support.csv"
same support.csv "$d/verify/support.csv"
python -m usd_spot.audit_support "$out/bars" "$out/margin" "$cache/raw" "$out/support.csv" "$out/support-review.json"
same support-review.json "$d/verify/support-review.json"
python -m usd_spot.pulse.clock "$out/bars" "$out/margin" "$out/archive" "$out/pulse-clock"
same pulse-clock "$p/lock"
python -m usd_spot.pulse.audit_clock "$out/bars" "$out/margin" "$cache/raw" "$out/archive" "$out/pulse-pred.json"
same pulse-pred.json "$p/verify/clock.json"
echo "[7/8] Daily tapes and pulse scores"
g++ -std=c++17 -O3 -Wall -Wextra -Werror margin_clock/check_prints.cpp -o "$out/decoder"
python -m usd_spot.pulse.prints "$cache/days" "$out/decoder" "$out/days.csv"
same days.csv "$p/verify/days.csv"
python -m usd_spot.pulse.evaluate "$out/pulse-grade"
same pulse-grade "$p/results"
python -m usd_spot.pulse.audit_score "$out/bars" "$out/pulse-results-check.json"
same pulse-results-check.json "$p/verify/results.json"
echo "[8/8] Match, classify, and check timing from the minute grid"
python -m usd_spot.pulse.match "$out/bars" "$out/matched.csv"
same matched.csv "$p/matched.csv"
python -m usd_spot.pulse.watch "$out/bars" "$out/watch"
same watch "$p/timing"
python -m usd_spot.pulse.audit_timing "$out/bars" "$out/verify-time.json"
same verify-time.json "$p/verify/timing.json"
echo "PASS: rebuilt historical studies agree with the frozen files"
