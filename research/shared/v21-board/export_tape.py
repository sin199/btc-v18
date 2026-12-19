"""Export the pinned Binance BTCUSDT five-minute archive with one day of context."""
from datetime import datetime, timezone
import json
from pathlib import Path
import sys

import numpy as np

HERE = Path(__file__).resolve().parent
sys.dont_write_bytecode = True
sys.path.insert(0, str(HERE.parent / "v21-team"))
from market import DAY, FIELDS, SLOT, STEP, inputs_ok, load

START = int(datetime(2026, 9, 16, tzinfo=timezone.utc).timestamp() * 1_000)
END = START + 91 * DAY  # 2026-12-16 00:00 UTC, exclusive for candle opens.


def export():
    inputs_ok()
    # Same loader as market6.venue_data("main")["bn"].
    bars, slots = load("bn")
    frame = bars.loc[(bars.t >= START) & (bars.t < END)]
    np.testing.assert_array_equal(frame.t, np.arange(START, END, STEP))
    if (frame.v <= 0).any():
        raise ValueError("Empty Binance candle in the archived replay")
    # Keep settlement observations to independently check realized funding.
    funding = []
    for t in range(START + SLOT, END + 1, SLOT):
        rate, mark, source = slots[t]
        if not (np.isfinite(rate) and 0 < mark < np.inf and source != "missing"):
            raise ValueError(f"Missing settlement at {t}")
        funding.append([t, rate, mark])
    payload = dict(start=START, step=STEP, bars=frame[FIELDS].to_numpy().tolist(),
                   funding=funding)
    output = HERE / "public" / "tape.json"
    output.write_text(json.dumps(payload, allow_nan=False, separators=(",", ":")) + "\n",
                      encoding="utf-8")
    print(f"Exported {len(frame)} Binance candles and {len(funding)} settlements")


if __name__ == "__main__":
    export()
