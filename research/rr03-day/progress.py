"""Read completed live slots without scoring the day or requesting any data."""
import argparse
import json
from pathlib import Path
import time

import review
from archive_day import files


def progress(live):
    run, states = review.manifest(live)
    now = time.time_ns() // 1_000_000
    due = min(review.SLOTS, max(0, (now - run["start_ms"] - review.LIMIT - 30_000) // review.STEP))
    print("Window", review.utc(run["start_ms"]), review.utc(run["end_ms"]), "settled slots", due)
    for k, state in states.items():
        print(k, "preflight", state["preflight"])
        if state["blocked"]:
            continue
        observed, receipts, missing = 0, 0, []
        for number in range(1, due + 1):
            close = run["start_ms"] + number * review.STEP
            stored = files(live / str(close) / k)
            market = review.inspect_market(close, k, stored, state, [])
            observed += int(market["status"] == "ready")
            if market["status"] != "ready":
                missing.append([review.utc(close), market["status"]])
            for mode in review.MODES:
                row = review.receipt_result(close, k, stored, mode)
                receipts += int(row["valid"])
                if not row["valid"]:
                    missing.append([review.utc(close), mode, row["reason"]])
        print(json.dumps(dict(venue=k, settled=due, ready=observed, valid_receipts=receipts,
                              exceptions=len(missing), latest=missing[-5:])))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("live", type=Path)
    progress(parser.parse_args().live)
