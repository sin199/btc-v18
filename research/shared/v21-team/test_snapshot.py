"""Paper-state transitions using synthetic five-minute data only."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import numpy as np
import pandas as pd

from snapshot import snapshot

N = 200 * 48
F = 300_000
T = N * F


def synthetic():
    close = np.repeat(200 + np.arange(201, dtype=float), 48)
    close[N-1] += .5
    close[N:N+2] = [401, 402]
    return pd.DataFrame(dict(t=np.arange(len(close))*F, o=close, h=close+1,
                             l=close-1, c=close, v=1.))


class TestSnapshot(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name)/"synthetic.csv"
        self.bars = synthetic()
        self.write()

    def write(self):
        self.bars.to_csv(self.path, index=False)

    def at(self, ts):
        result = snapshot(self.path, "bn", ts)
        self.assertFalse(result["trade_allowed"])
        self.assertEqual(result["mode"], "paper_research_only")
        return result

    def test_transitions_and_exact_entry_boundary(self):
        self.assertEqual(self.at(T-1)["status"], "warmup")
        for t, state in [(T, "waiting_confirmation"), (T+2*F-1, "waiting_confirmation"),
                         (T+2*F, "waiting_entry"), (T+3*F-1, "waiting_entry"),
                         (T+3*F, "entry_boundary"), (T+3*F+1, "expired_no_chase")]:
            x = self.at(t)
            self.assertEqual((x["status"], x["signal_ms"], x["side"]), (state, T, 1))
            self.assertEqual(x["entry_ms"], None if t < T+2*F else T+3*F)
            self.assertIsNone(x["entry_zero_volume"])
        self.assertEqual(self.at(T+48*F)["signal_ms"], T+48*F)

    def test_unfinished_row_unread_and_volume_flag(self):
        now = T+3*F+1
        expected = self.at(now)
        self.bars.loc[N+3:, ["o", "h", "l", "c", "v"]] = np.nan
        self.write()
        self.assertEqual(self.at(now), expected)
        self.bars = synthetic()
        self.bars.loc[N+3, "v"] = 0
        self.write()
        closed = self.at(T+4*F)
        self.assertTrue(closed["entry_zero_volume"] and closed["last_zero_volume"])
        self.assertEqual(closed["status"], "expired_no_chase")

    def test_stale_and_gap(self):
        self.bars = self.bars.iloc[:N]
        self.write()
        x = self.at(T+F)
        self.assertEqual((x["status"], x["lag_ms"], x["eligible"]), ("stale", F, False))
        self.bars = self.bars.drop(index=100)
        self.write()
        with self.assertRaises(ValueError):
            self.at(T)

    def test_no_confirmation_and_zero_signal(self):
        self.bars.loc[N:, ["o", "h", "l", "c"]] = [399.5, 400., 399., 399.5]
        self.write()
        x = self.at(T+12*F)
        self.assertEqual((x["status"], x["entry_reason"]), ("skip", "timeout"))
        self.bars.loc[N-1, "v"] = 0
        self.write()
        x = self.at(T)
        self.assertEqual((x["status"], x["eligible"], x["signal_zero_volume"]), ("skip", False, True))

    def test_cli(self):
        data = subprocess.check_output([sys.executable, "-B", str(Path(__file__).with_name("snapshot.py")),
                                        "--bars", self.path, "--venue", "okx", "--asof", str(T)])
        x = json.loads(data)
        self.assertEqual((x["venue"], x["closed_through_ms"], x["raw_side"]), ("okx", T, 1))


if __name__ == "__main__":
    unittest.main()
