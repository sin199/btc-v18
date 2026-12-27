#!/usr/bin/env bash
# Run from any directory. A new destination holds reproductions. Original results stay read-only.
set -euo pipefail
export PYTHONDONTWRITEBYTECODE=1 OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 MKL_NUM_THREADS=1
export NEAR_JOBS="${NEAR_JOBS:-3}"
if [[ $# -lt 2 || $# -gt 3 || ! $1 =~ ^(quick|source|double)$ ]]; then
    echo 'usage: bash near/replay.sh {quick|source|double} new-output-dir [market-cache]' >&2
    exit 2
fi
mode=$1
mkdir -- "$2"
log=$(cd "$2" && pwd)
if [[ $mode != quick ]]; then
    mkdir -p -- "${3:?source and double require a cache directory}"
    cache=$(cd "$3" && pwd)
fi
cd "$(dirname "$0")/.."
echo 'Checking all registered digests'
(cd near && for set in *.sha256; do sha256sum --quiet -c "$set"; done)
python3 -m unittest discover -s near -t .
run() {
    printf 'Replaying %s\n' "$1"
    python3 -m "near.$1" "${@:2}"
}
match() {
    if [[ -d $1 ]]; then
        diff -qr "$1" "$2"
    else
        cmp "$1" "$2"
    fi
}
run predict near/health "$log/locked"
match near/locked "$log/locked"
run audit_fit "$log/refit.json"
match near/review_fit.json "$log/refit.json"
run price.predict "$log/locked13"
match near/price/locked "$log/locked13"
run score "$log/results"
match near/results "$log/results"
run jitter "$log/delay"
match near/delay "$log/delay"
run price.score "$log/results13"
match near/price/results "$log/results13"
run arrival.evaluate "$log/delivery"
match near/arrival/results "$log/delivery"
for section in near near/price; do
    file=$(basename "$section")
    run audit_scores "$section" "$log/$file-scores.json"
    match "$section/review_scores.json" "$log/$file-scores.json"
    run audit_timing "$section" "$log/$file-timing.json"
    match "$section/review_timing.json" "$log/$file-timing.json"
done
run price.ceiling.solve "$log/limits.csv"
match near/price/ceiling/limits.csv "$log/limits.csv"
run price.ceiling.check "$log/limits.csv" "$log/counts.json"
match near/price/ceiling/audit.json "$log/counts.json"
run review.workbook "$log/BTC-research.xlsx"
match near/review/BTC-research.xlsx "$log/BTC-research.xlsx"
run review.check_workbook "$log/BTC-research.xlsx" "$log/xlsx-check.json"
match near/review/xlsx-check.json "$log/xlsx-check.json"
echo 'MATCH quick: fitted calls, outcomes, resampling, costs, timing and recall'
if [[ $mode == quick ]]; then exit 0; fi
run archive "$cache/market" "$log/sources.csv"
match near/sources.csv "$log/sources.csv"
run inputs "$cache/market" "$log/inputs"
match near/inputs "$log/inputs"
run audit_book "$cache/market" "$log/health"
match near/health "$log/health"
run price.inputs download "$cache/raw13"
run price.inputs build "$cache/raw13" "$log/inputs13"
match near/price/inputs "$log/inputs13"
run price.audit_fit "$cache/raw13" "$log/refit13.json"
match near/price/review_fit.json "$log/refit13.json"
run price.reconcile_day "$cache/raw13" "$cache/exception" "$log/check-day"
diff -qr --exclude=README.md near/price/discrepancy "$log/check-day"
run arrival.annotate "$cache/raw13" "$cache/market" "$log/states13.csv.gz"
match near/arrival/states.csv.gz "$log/states13.csv.gz"
g++ -O3 -std=c++17 -Wall -Wextra -Werror spot/prints/decode.cpp -o "$log/decode"
run tape collect "$log/decode" "$cache/fills" near/trades.csv "$log/rollup.csv"
match near/rollup.csv "$log/rollup.csv"
run price.tape fetch "$log/decode" "$cache/fills13" "$log/rollup13.csv"
match near/price/rollup.csv "$log/rollup13.csv"
run outcomes "$cache/market" "$cache/fills" "$log/rollup.csv" "$log/market"
match near/market "$log/market"
run price.outcomes "$cache/raw13" "$cache/fills13" "$log/rollup13.csv" "$log/market13"
match near/price/market "$log/market13"
a=$(python3 -c 'from pathlib import Path;from near.tape import *; print(folder(Path("."),schedule(load_clock().t)))')
b=$(python3 -c 'from pathlib import Path;from near.price.tape import *;print(folder(Path("."),schedule(clock().t)))')
run audit_paths "$cache/market" "$cache/june" "$cache/fills/$a" "$log/paths.json"
match near/review_paths.json "$log/paths.json"
run price.audit_paths "$cache/raw13" "$cache/fills13/$b" "$log/paths13.json"
match near/price/review_paths.json "$log/paths13.json"
run arrival.audit "$cache/fills13/$b" "$cache/fills/$a" "$log/arrival.json"
match near/arrival/review.json "$log/arrival.json"
echo 'MATCH source: archives, book, minute features, trade paths and independent status'
if [[ $mode == source ]]; then exit 0; fi
run readback "$cache/proof" "$log/readback.csv"
match near/readback.csv "$log/readback.csv"
run price.readback "$cache/proof13" near/price/rollup.csv "$log/readback13.csv"
match near/price/readback.csv "$log/readback13.csv"
echo 'MATCH double: separate raw trade decoders'
