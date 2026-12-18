"""V21 four-hour direct-entry clock. A local, read-only paper decision."""
import argparse
import csv
import json
from pathlib import Path
import sys

import range_gate
import trend

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "v21-team"))
from direction import decide
from regime import BLOCK, STEP, classify
from snapshot import PAPER, read_closed


def choose(bars, i, side, regime):
    """Apply only the appropriate selector to a previously qualified direction."""
    if side == 0:
        return 0, "filtered"
    if regime not in ("trend", "expansion", "range"):
        raise ValueError("Unknown trading regime")
    selector = range_gate if regime == "range" else trend
    keep, reason = selector.select(bars.iloc[:i+1], i, side, regime)
    return (int(side) if keep else 0), reason


def snapshot(path, venue, asof):
    if venue not in ("bn", "okx") or asof < 0:
        raise ValueError("Expected bn or okx and a nonnegative UTC millisecond timestamp")
    bars = read_closed(path, asof)
    expected = asof - asof % STEP
    end = int(bars.t.iat[-1])+STEP if len(bars) else None
    data = dict(**PAPER, venue=venue, asof_ms=asof, closed_through_ms=end,
                expected_close_ms=expected, eligible=False, side=0, regime=None,
                signal_ms=None, entry_ms=None, expiry_ms=None, entry_zero_volume=None,
                last_zero_volume=bool(bars.v.iat[-1]==0) if len(bars) else None)
    if end != expected:
        return dict(data, status="stale", lag_ms=expected-end if end is not None else None)
    if len(bars) < BLOCK:
        return dict(data, status="warmup")

    # Do not let incomplete four-hour blocks reach either eligibility filter.
    closed = bars.iloc[:len(bars)//BLOCK*BLOCK]
    state = classify(closed).tail(1)
    gate = decide(closed, state).iloc[0]
    i = int(state.index[0])
    signal = int(closed.t.iat[i])+STEP
    regime = state.regime.iat[0]
    side, reason = choose(closed, i, int(gate.side), regime)
    data.update(signal_ms=signal, expiry_ms=signal+BLOCK*STEP, regime=regime,
                raw_side=int(gate.raw_side), gate_side=int(gate.side), gate_reason=gate.gate_reason,
                selection_reason=reason, side=side, eligible=bool(side),
                signal_zero_volume=bool(closed.v.iat[i]==0))
    if not side:
        return dict(data, status="warmup" if gate.gate_reason=="warmup" else "skip")

    entry = signal+STEP
    data["entry_ms"] = entry
    if i+2 < len(bars):
        data["entry_zero_volume"] = bool(bars.v.iat[i+2]==0)
    if asof < entry:
        return dict(data, status="waiting_entry")
    return dict(data, status="entry_boundary" if asof==entry else "expired_no_chase")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--bars", type=Path, required=True)
    cli.add_argument("--venue", choices=("bn", "okx"), required=True)
    cli.add_argument("--asof", type=int, required=True)
    args = cli.parse_args()
    try:
        output = snapshot(args.bars, args.venue, args.asof)
    except (ValueError, OSError, TypeError, csv.Error, OverflowError) as exc:
        print(json.dumps(dict(**PAPER, status="invalid_input", error=str(exc)), ensure_ascii=False))
        raise SystemExit(2)
    print(json.dumps(output, allow_nan=False, ensure_ascii=False))
