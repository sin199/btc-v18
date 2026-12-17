#!/usr/bin/env bash
# Offline replay. The optional parameter is a clean, local history checkout.
set -euo pipefail
cd "$(dirname "$0")"
export PYTHONDONTWRITEBYTECODE=1
out=$(mktemp -d)
trap 'rm -rf -- "$out"' EXIT
(cd .. && sha256sum --quiet -c CHECKSUMS)
(cd ../codex-b && sha256sum --quiet -c SHA256SUMS)
sha256sum --quiet -c SHA256SUMS
if [[ $# -gt 0 ]]; then
    python legacy.py "$1" "$out/legacy.csv"
    cmp legacy.csv "$out/legacy.csv"
fi
python study.py --output "$out/results"
python check.py "$out/results"
diff -rq results "$out/results"
python diagnose.py "$out/results" "$out/diagnostics"
diff -rq diagnostics "$out/diagnostics"
echo 'PASS A01 reproduction. Check results/gates.csv for research criteria.'
