"""Synthetic tests for the selectors, complete-bar cutoff and no-chase clock."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import numpy as np
import pandas as pd

from clock4 import choose, snapshot

F = 300_000
N = 200*48
T = N*F


def synthetic():
    c = np.repeat(200 + np.arange(201, dtype=float), 48)
    b = pd.DataFrame(dict(t=np.arange(len(c))*F, o=c, h=c+1, l=c-1, c=c, v=1.))
    b.loc[N-1, "c"] += .5
    return b


class ClockTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name)/"synthetic.csv"
        self.bars = synthetic()
        self.write()

    def write(self):
        self.bars.to_csv(self.path, index=False)

    def at(self, ts):
        row = snapshot(self.path, "bn", ts)
        self.assertEqual(row["mode"], "paper_research_only")
        self.assertFalse(row["trade_allowed"])
        return row

    def test_both_selectors_and_rejection(self):
        self.assertEqual(choose(self.bars, N-1, 0, "warmup"), (0, "filtered"))
        for name in ("trend", "expansion"):
            self.assertEqual(choose(self.bars, N-1, 1, name), (1, "pass"))
            self.assertEqual(choose(self.bars, N-1, -1, name), (0, "no_progress"))
        b = self.bars.copy()
        b.loc[:, ["o","h","l","c"]] = [100.,101.,99.,100.]
        b.loc[N-4, ["l","c"]] = [97.,97.]
        b.loc[N-3, ["l","o"]] = [97.,97.]
        b.loc[N-1, ["l","c"]] = [98.,98.5]
        self.assertEqual(choose(b, N-1, 1, "range"), (1, "pass"))
        self.assertEqual(choose(b, N-1, -1, "range"), (0, "low_room"))

    def test_qualified_short(self):
        orig = self.bars.copy()
        for dest, src in zip("ohlc", "olhc"):
            self.bars[dest] = 600 - orig[src]
        self.write()
        x = self.at(T)
        self.assertEqual((x["regime"], x["gate_side"], x["side"]), ("trend", -1, -1))

    def test_direct_entry_and_next_signal(self):
        self.assertEqual(self.at(T-1)["status"], "warmup")
        for ts, status in [(T,"waiting_entry"), (T+F-1,"waiting_entry"),
                           (T+F,"entry_boundary"), (T+F+1,"expired_no_chase")]:
            x = self.at(ts)
            self.assertEqual((x["status"], x["signal_ms"], x["entry_ms"]), (status,T,T+F))
            self.assertTrue(x["eligible"])
            self.assertIsNone(x["entry_zero_volume"])
        self.assertEqual(self.at(T+48*F)["signal_ms"], T+48*F)

    def test_active_candle_is_not_used(self):
        expected = self.at(T+F+1)
        self.bars.loc[N+1:, ["o","h","l","c","v"]] = np.nan
        self.write()
        self.assertEqual(self.at(T+F+1), expected)
        self.bars = synthetic()
        self.bars.loc[N+1, "v"] = 0
        self.write()
        self.assertIsNone(self.at(T+F)["entry_zero_volume"])
        self.assertTrue(self.at(T+2*F)["entry_zero_volume"])

    def test_stale_and_zero_signal(self):
        self.bars = self.bars.iloc[:N].copy()
        self.bars.loc[N-1,"v"] = 0
        self.write()
        x = self.at(T)
        self.assertTrue(x["signal_zero_volume"])
        self.assertEqual((x["status"], x["entry_ms"], x["selection_reason"]), ("skip", None, "filtered"))
        self.assertEqual(self.at(T+F)["status"], "stale")

    def test_cli(self):
        cmd = [sys.executable, "-B", str(Path(__file__).with_name("clock4.py")),
               "--bars", self.path, "--venue", "okx", "--asof", str(T)]
        x = json.loads(subprocess.check_output(cmd))
        self.assertEqual((x["venue"], x["side"], x["entry_ms"]), ("okx", 1, T+F))
        self.assertFalse(x["trade_allowed"])


if __name__ == "__main__":
    unittest.main()
