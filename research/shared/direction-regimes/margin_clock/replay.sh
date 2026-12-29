#!/usr/bin/env bash
# Run from the parent of margin_clock. No raw files or outputs in the checkout.
set -euo pipefail
if [[ $# -lt 2 || $# -gt 3 || ! -f margin_clock/REVIEW.sha256 ]]; then
    echo 'Usage from direction-regimes: bash margin_clock/replay.sh CACHE NEW_DIRECTORY [--render]' >&2
    exit 2
fi
if [[ $# == 3 && "$3" != "--render" ]]; then
    echo 'Expected --render or no third argument' >&2
    exit 2
fi
export LC_ALL=C.UTF-8 TZ=UTC
export PYTHONDONTWRITEBYTECODE=1 OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=2 MKL_NUM_THREADS=1 NUMEXPR_NUM_THREADS=1
unset PYTHONOPTIMIZE PYTHONPATH
umask 077
src="$PWD/margin_clock"
cache=$(realpath -m "$1")
work=$(realpath -m "$2")
for path in "$cache" "$work"; do
    case "$path/" in "$PWD/"*) echo "Use directories outside direction-regimes" >&2; exit 2 ;; esac
done
[[ ! -e "$work" ]] || { echo 'The output directory must be new' >&2; exit 2; }
(cd "$src" && sha256sum --quiet -c REVIEW.sha256 -c QUICK.sha256 -c INPUTS.sha256)
mkdir -p "$cache"
mkdir "$work"
mkdir -p "$work/tree/margin_clock/sources" "$work/tmp"
export TMPDIR="$work/tmp" MPLCONFIGDIR="$work/matplotlib"
R=margin_clock
# Only pinned pre-existing dependencies, protocols, source files and digests enter the scratch tree.
python3 -S - "$work/tree" <<'PY'
from pathlib import Path
from shutil import copyfile
import sys
dest = Path(sys.argv[1])
root = Path.cwd()
m = root / "margin_clock"
keep = [p for p in m.iterdir() if p.suffix in {".py", ".cpp", ".sha256", ".md", ".sh", ".txt"}]
for f in ("INPUTS", "QUICK"):
    for row in (m/(f+".sha256")).read_text().splitlines():
        p = (m/row.split("  ", 1)[1]).resolve()
        if not p.is_relative_to(root) or p.is_relative_to(m):
            raise ValueError(p)
        keep.append(p)
for p in keep:
    target = dest / p.relative_to(root)
    target.parent.mkdir(parents=True, exist_ok=True)
    copyfile(p, target)
PY
cd "$work/tree"
verify_stage() {
    (cd "$R" && sha256sum --quiet -c "$1.sha256")
    echo "Checked $1"
}
for key in DESIGN CODE INPUTS QUICK UPDATE_CODE PAIR_CODE CUT_CODE; do verify_stage "$key"; done
python3 -m unittest discover -s "$R" -t .
g++ -O3 -std=c++17 -Wall -Wextra -Werror "$R/check_prints.cpp" -o "$work/check_prints"
python3 -m margin_clock.stress "$work/check_prints"
p="$work/input"
m="$work/original"
python3 -m onset_clock.source "$cache/months" "$p"
cmp "$p/source.json" onset_clock/months.json
cmp "$p/settlements.csv" onset_clock/settlements.csv
python3 -m margin_clock.audit_binance "$cache/months" "$p" "$R/sources/binance.json"
cmp "$src/sources/binance.json" "$R/sources/binance.json"
python3 -u -m margin_clock.history "$cache/bitfinex" "$m" --pins "$src/sources/pages.csv"
cp "$m/pages.csv" "$m/summary.json" "$R/sources/"
python3 -m margin_clock.audit_positions "$cache/bitfinex" "$m" "$R/position-check"
verify_stage MARKET
python3 -m margin_clock.probe "$cache/probe" "$m" "$R/gap-probe"
verify_stage REQUERY
python3 -m margin_clock.clock "$p" "$m" "$R/calendar"
python3 -m margin_clock.warmup "$p" "$m" "$R/calendar/warmup.csv.gz"
verify_stage CALENDAR
python3 -m margin_clock.model "$p" "$m" "$R/calendar" "$R/locked"
verify_stage FORECAST
python3 -m margin_clock.refresh "$p" "$m" "$R/updates.csv"
verify_stage UPDATE_LOCK
python3 -m margin_clock.pair "$R/pairs.csv"
verify_stage PAIR_LOCK
python3 -m margin_clock.audit_pair lock "$p" "$R/pairs-check.json"
verify_stage PAIR_CONFIRM
python3 -m margin_clock.availability "$p" "$m" "$R/availability"
python3 -m margin_clock.audit_lock "$p" "$m" "$R/calendar" "$R/locked" "$R/lock-check.json"
python3 -m margin_clock.audit_arrival lock "$p" "$m" "$R/update-check.json"
verify_stage CONFIRM
python3 -m margin_clock.receipts "$p" "$R/observations"
verify_stage RECEIPTS
python3 -m margin_clock.raw_days "$cache/daily" "$work/check_prints" "$work/first_id" "$R/raw"
verify_stage FIRST
python3 -m margin_clock.exception "$cache" "$R/exception.json"
cmp "$src/exception.json" "$R/exception.json"
mkdir "$R/examples"
for window in primary recent; do
    python3 -S -m margin_clock.example "$window" --cache "$cache" > "$R/examples/$window.json"
done
verify_stage EXAMPLES
python3 -m margin_clock.analysis "$R/observations/ledger.csv.gz" "$R/results"
python3 -m margin_clock.coverage "$R/coverage"
python3 -m margin_clock.arrival_results "$R/arrival"
python3 -m margin_clock.limits "$R/limits.csv"
verify_stage RESULTS
python3 -m margin_clock.pair_results "$R/paired"
verify_stage PAIRED
python3 -m margin_clock.cuts "$R/cuts.csv"
verify_stage THRESHOLD
python3 -S -m margin_clock.audit_cuts "$R/cuts-check.json"
python3 -m margin_clock.audit_pair full "$p" "$R/paired-check.json"
python3 -m margin_clock.lead "$R/lead"
python3 -m margin_clock.audit_economics "$p" "$R/economic-check.json"
python3 -m margin_clock.audit_waves "$R/waves-check.json"
python3 -m margin_clock.audit_arrival full "$p" "$m" "$R/arrival-check.json"
python3 -S -m margin_clock.audit_limits "$R/limits-check.json"
python3 -S -m margin_clock.audit_lead "$R/lead-check.json"
verify_stage CHECKS
if [[ $# == 3 ]]; then
    python3 -m margin_clock.report "$R/report"
    verify_stage REVIEW
    python3 -S -m margin_clock.offline
else
    (cd "$R" && awk '$2 !~ /^report\// {print}' REVIEW.sha256 | sha256sum --quiet -c -)
fi
echo 'PASS - replay matches the released study'
