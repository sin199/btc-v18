"""Read a local V21 paper snapshot. Never submit orders or consume unfinished candles."""
import argparse
import csv
import json
from pathlib import Path

import numpy as np
import pandas as pd

from direction import decide
from entry import confirm, WAIT
from regime import classify, BLOCK, STEP

PAPER = {"mode": "paper_research_only", "trade_allowed": False}


def read_closed(path, asof):
    """Stop at the first not-yet-closed row, before parsing its prices or volume."""
    def records():
        with Path(path).open(encoding="utf-8-sig", newline="") as source:
            reader = csv.DictReader(source)
            if sorted(reader.fieldnames or []) != sorted("tohlcv"):
                raise ValueError("Expected t,o,h,l,c,v columns")
            for row in reader:
                t = int(row["t"])
                if t + STEP > asof:
                    break
                yield (t, *(float(row[k]) for k in "ohlcv"))

    bars = pd.DataFrame.from_records(records(), columns=list("tohlcv"))
    if bars.empty:
        return bars
    if bars.t.iat[0] % 86_400_000 or not (np.diff(bars.t) == STEP).all():
        raise ValueError("Expected uninterrupted five-minute bars from UTC midnight")
    if not (np.isfinite(bars.to_numpy()).all() and (bars.v >= 0).all()
            and (bars.l > 0).all() and (bars.l <= np.minimum(bars.o, bars.c)).all()
            and (bars.h >= np.maximum(bars.o, bars.c)).all()):
        raise ValueError("Invalid closed OHLCV")
    return bars


def snapshot(path, venue, asof):
    if venue not in ("bn", "okx") or asof < 0:
        raise ValueError("Expected bn or okx and a nonnegative UTC epoch in milliseconds")
    bars = read_closed(path, asof)
    expected = asof - asof % STEP
    end = int(bars.t.iat[-1]) + STEP if len(bars) else None
    result = dict(**PAPER, venue=venue, asof_ms=asof, expected_close_ms=expected,
                  closed_through_ms=end, signal_ms=None, regime=None, side=0,
                  eligible=False, confirmed_ms=None, entry_ms=None, entry_zero_volume=None,
                  last_zero_volume=bool(bars.v.iat[-1] == 0) if len(bars) else None)
    if end != expected:
        return dict(result, status="stale", lag_ms=expected-end if end is not None else None)
    if len(bars) < BLOCK:
        return dict(result, status="warmup")

    state = classify(bars).tail(1)
    gate = decide(bars, state).iloc[0]
    i = int(state.index[0])
    signal = int(bars.t.iat[i]) + STEP
    result.update(signal_ms=signal, confirm_deadline_ms=signal+WAIT*STEP,
                  expiry_ms=signal+BLOCK*STEP, regime=state.regime.iat[0],
                  raw_side=int(gate.raw_side), side=int(gate.side), eligible=bool(gate.side),
                  gate_reason=gate.gate_reason, signal_zero_volume=bool(bars.v.iat[i] == 0))
    if not gate.side:
        return dict(result, status="warmup" if gate.gate_reason == "warmup" else "skip")

    j, reason = confirm(bars, i, int(gate.side), result["regime"])
    result["entry_reason"] = reason
    if j is None:
        return dict(result, status="waiting_confirmation" if reason == "pending" else "skip")

    entry = int(bars.t.iat[j]) + 2*STEP
    result.update(confirmed_ms=entry-STEP, entry_ms=entry)
    if j+2 < len(bars):
        result["entry_zero_volume"] = bool(bars.v.iat[j+2] == 0)
    if asof < entry:
        return dict(result, status="waiting_entry")
    return dict(result, status="entry_boundary" if asof == entry else "expired_no_chase")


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
