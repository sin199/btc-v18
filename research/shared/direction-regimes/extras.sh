#!/usr/bin/env bash
# Extra checks after replay.sh, using its verified external cache.
set -euo pipefail
if (( $# != 2 )); then
    echo 'Usage: bash extras.sh /path/to/cache /path/to/new-output' >&2
    exit 2
fi
cache=$(realpath "$1")
result=$(realpath -m "$2")
cd "$(dirname "$0")"
mkdir "$result"
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 MKL_NUM_THREADS=1 PYTHONDONTWRITEBYTECODE=1
execute_module() {
    python3 -B -W error -m "$@"
}
for manifest in *.sha256; do sha256sum --quiet -c "$manifest"; done
execute_module unittest depth.test_health delivery.test_limits delivery.test_filter
execute_module delivery.ceilings "$cache/raw" "$result/bounds"
diff -qr delivery/results "$result/bounds"
execute_module delivery.verify "$cache/raw" "$result/bounds" "$result/limits.json"
cmp delivery/check.json "$result/limits.json"
execute_module delivery.select "$result/selection.csv"
cmp delivery/selection.csv "$result/selection.csv"
execute_module delivery.measure "$result/selection.csv" "$result/screen"
diff -qr delivery/screen_results "$result/screen"
execute_module delivery.check_filter "$cache/raw" "$result/filter.json"
cmp delivery/filter_check.json "$result/filter.json"
echo 'Subset limits and the past-only rejection rule match.'
execute_module depth.health "$cache/book" "$result/health"
diff -qr depth/health_results "$result/health"
execute_module depth.check_health "$cache/book" "$result/health" "$result/health_check.json"
cmp depth/health_check.json "$result/health_check.json"
echo 'Book integrity review matches.'
