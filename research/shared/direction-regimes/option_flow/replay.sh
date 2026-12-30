#!/usr/bin/env bash
# Rebuild only OF01. Never write to pinned inputs. Optional public venue and BTC archive checks.
set -euo pipefail
umask 077
if [[ $# != 1 && $# != 2 && $# != 6 ]]; then
    echo "Usage: bash option_flow/replay.sh NEW_OUTPUT [PUBLIC_CACHE [MONTHS BARS FLOW TAPE]]" >&2
    exit 2
fi
out=$(realpath -m -- "$1")
if [[ $# -ge 2 ]]; then cache=$(realpath -m -- "$2"); fi
if [[ $# == 6 ]]; then
    months=$(realpath -- "$3")
    bars=$(realpath -- "$4")
    flow=$(realpath -- "$5")
    tape=$(realpath -- "$6")
fi
cd -- "$(dirname -- "$0")/.."
repo=$(git rev-parse --show-toplevel 2>/dev/null || pwd -P)
for name in "$out" "${cache:-$out}"; do
    case "$name/" in "$repo/"*|/) echo "Use external paths." >&2; exit 2 ;; esac
done
unset PYTHONPATH PYTHONOPTIMIZE
export LC_ALL=C.UTF-8 TZ=UTC PYTHONDONTWRITEBYTECODE=1
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=2 MKL_NUM_THREADS=1 NUMEXPR_NUM_THREADS=1
export TMPDIR="$out/tmp" XDG_CACHE_HOME="$out/xdg" MPLCONFIGDIR="$out/mpl"
mkdir -p -- "$(dirname -- "$out")"
mkdir -- "$out" "$TMPDIR" "$XDG_CACHE_HOME" "$MPLCONFIGDIR"
d=option_flow
run() { local name=$1; shift; python -m "option_flow.$name" "$@"; }
same() { diff -qr -- "$out/$1" "$d/$2"; }
echo "[1] Offline manifest, regression suite and independent ledger"
( cd "$d"; for pin in *.sha256; do sha256sum --quiet -c "$pin"; done )
python -m unittest discover -s "$d" -t .
python -S -m option_flow.portable "$out/ledger.json"
same ledger.json audit/ledger.json
source_dir="$d/source"
if [[ $# -ge 2 ]]; then
    echo "[2] Public BTC option events, forward and reverse"
    mkdir -p -- "$cache"
    run fetch "$cache/deribit" asc
    run fetch "$cache/deribit" desc
    run archive "$cache/deribit" "$out/source"
    run coherence "$cache/deribit" "$out/source" "$out/coverage"
    run reverse "$cache/deribit" "$out/source" "$out/reverse"
    # New API responses carry new request timestamps. Economic fields must still be identical.
    for f in source/windows.csv source/minutes.csv.gz source/source.json coverage reverse/verified.csv reverse/check.json; do
        same "$f" "$f"
    done
    source_dir="$out/source"
fi
echo "[3] Chronology, original prediction lock and paired scores"
run model "$source_dir" "$out/lock"
same lock lock
run score "$out/lock" "$out/results"
same results results
run information "$out/results" "$out/information"
same information information
run audit_fit "$out/models.json"
same models.json audit/models.json
run audit_bands "$out/intervals.json"
same intervals.json audit/intervals.json
if [[ $# == 6 ]]; then
    echo "[4] Public BTCUSDT futures data, independent clock and settlement verification"
    g++ -std=c++17 -O3 margin_clock/check_prints.cpp -o "$out/decoder"
    python -m margin_clock.audit_binance "$months" "$bars" "$out/perp-audit.json"
    python -m quarter_flow.audit_predict "$bars" "$flow" "$out/forecast-audit.json"
    python -m quarter_flow.audit_market "$bars" "$out/market-audit.json"
    python -m quarter_flow.audit_precise "$bars" "$tape" "$out/audit-precise.json"
    for f in perp-audit forecast-audit market-audit audit-precise; do same "$f.json" "binance/$f.json"; done
    run dayproof "$bars" "$cache/recheck" "$out/decoder" "$out/days"
    for f in days.csv minutes.csv.gz proof.json sample.csv; do same "days/$f" "binance/$f"; done
    run audit_price "$bars" "$tape" "$out/prices.json"
    same prices.json audit/prices.json
fi
echo "OF01 comparison complete for requested level."
