#!/usr/bin/env bash
# Offline checks only. Run in a fresh checkout with the pinned Python dependencies installed.
set -euo pipefail
cd "$(dirname "$0")"

for v in v15 v16 v17; do
  node build.mjs "$v"
  (
    cd "$v"
    node scripts/check-transfer.mjs
    if [[ "$v" == v15 ]]; then
      node scripts/check-binance.mjs study/binance-sample.json
    else
      node scripts/check-binance.mjs
    fi
    if [[ "$v" == v16 ]]; then
      node scripts/check-trend.mjs "$PWD/study/data.cjs"
    elif [[ "$v" == v17 ]]; then
      node scripts/check-trend.mjs
    fi
  )
done

cmp muse/v15.cjs v15/src/muse-v15.txt
cmp reports/BTC-V16-Binance.xlsx v16/src/trend-review.xlsx
cmp reports/BTC-V17-Study.xlsx v17/src/v17-study.xlsx
(
  cd v17
  node --input-type=module -e '
    import {observer} from "./scripts/v17-muse.mjs"
    import {readFileSync} from "node:fs"
    if (observer !== readFileSync("../muse/v17.cjs","utf8")) throw Error("V17 Muse mismatch")
  '
)
node muse/v15.cjs --test
node muse/v17.cjs --test
node v15/study/replay.cjs
(
  cd v16/study
  node run.cjs
  node -e '
    const fs = require("node:fs")
    const digest = require("node:crypto").createHash("sha256").update(fs.readFileSync("study.json")).digest("hex")
    require("node:assert/strict").equal(digest,fs.readFileSync("reference.sha256","utf8").trim())
    console.log("V16 PASS: historical study SHA-256 matches.")
  '
)
(
  cd v17/study
  node features.cjs
  python train.py
  cmp fit/v17-bn.json ../src/v17-bn.json
  cmp fit/v17-okx.json ../src/v17-okx.json
  cd ..
  node scripts/check-v17.mjs "$PWD/study"
)
echo "PASS: V15 / V16 / V17.1 offline archive verified"
