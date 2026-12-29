"""Checks for the new forward observation transport and entry evidence."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import numpy as np
import pandas as pd

from core import CAL, H, STEP, archive
from entry_observe import assess, candles, capture, confirm_entry, save_once, verify_capture, verify_outcome


def case(side=1):
    t = 1798495200000
    price, stop, top = 10000., 10000.-20*side, 10000.+50*side
    record = dict(saved_after_ms=t+27_000,
                  decision=dict(t=t, side=side, venue="okx", observed_ms=t+20_000,
                                plan=dict(reference=price, stop=stop, side=side, entry_open_ms=t+STEP)),
                  candles=[dict(t=t+j*STEP, open=price, high=10020., low=9980., close=price, volume=1.)
                           for j in (-2, -1, 0)])
    path = pd.DataFrame(dict(t=t+np.arange(1,H+1)*STEP, open=price, high=10010., low=9990.,
                             close=price, volume=1., venue="okx"))
    path.loc[2:, ["open", "high", "low", "close"]] = [
        top, max(top, price)+1, min(top, price)-1, top]
    entry = dict(t=t+STEP+2, previous_t=t+STEP-1, trade_id=101, previous_trade_id=100, price=price)
    return record, path, entry


class Observer(unittest.TestCase):
    def test_open_and_direction(self):
        for side in (1, -1):
            record, path, entry = case(side)
            result = assess(record, path, entry)
            self.assertEqual(result["status"], "filled")
            self.assertTrue(result["joint_hit"])
            self.assertEqual(result["first_35_bar"], 3)
            self.assertAlmostEqual(result["observed_lead_minutes"], 14.55)
            self.assertEqual(result["exit_reason"], "open_target")

    def test_missing_mismatched_and_stopped(self):
        record, path, entry = case()
        self.assertEqual(assess(record, path, None)["status"], "awaiting_open_evidence")
        self.assertEqual(assess(record, path, dict(entry, trade_id=102))["status"], "open_evidence_mismatch")
        self.assertEqual(assess(record, path, dict(entry, price=10012.))["status"], "open_evidence_mismatch")
        path.loc[0, "low"] = 9979.
        self.assertEqual(assess(record, path, entry)["status"], "wait_stop")
        path.loc[0, "low"] = 9990.
        path.loc[1, ["high", "low"]] = [10051., 9979.]
        self.assertEqual(assess(record, path, entry)["exit_reason"], "stop")

    def test_opening_clock_never_replays_expired_plan(self):
        record, path, entry = case()
        opened = record["decision"]["t"]+STEP
        with patch("entry_observe.verify_capture"), patch("entry_observe._clock", return_value=opened-1):
            self.assertEqual(confirm_entry(record)["status"], "pending_open")
        with patch("entry_observe.verify_capture"), patch("entry_observe._clock", return_value=opened+15_001):
            self.assertEqual(confirm_entry(record)["status"], "opening_window_elapsed")
        with (patch("entry_observe.verify_capture"), patch("entry_observe._clock", side_effect=(opened+1, opened+4_000)),
              patch("entry_observe.candles", return_value=path.iloc[:1]), patch("entry_observe.settlement", return_value=entry)):
            self.assertEqual(confirm_entry(record)["status"], "entry_confirmed")
        with (patch("entry_observe.verify_capture"), patch("entry_observe._clock", side_effect=(opened+1, opened+15_001)),
              patch("entry_observe.candles", return_value=path.iloc[:1]), patch("entry_observe.settlement", return_value=entry)):
            self.assertEqual(confirm_entry(record)["status"], "opening_window_elapsed")

    def test_late_start_and_overwrite(self):
        b = archive("okx", CAL+500).assign(venue="okx").iloc[-1152:].reset_index(drop=True)
        t = int(b.t.iloc[-1])
        with patch("entry_observe._clock", side_effect=(t+10_000,t+11_000,t+12_000)), patch("entry_observe.candles", return_value=b):
            record = capture("okx")
        verify_capture(record)
        expected = "pending_maturity" if record["decision"]["side"] else "watch"
        with patch("entry_observe._clock", return_value=t+12_000):
            self.assertEqual(verify_outcome(record)["status"], expected)
        with patch("entry_observe._clock", side_effect=(t+10_000,t+11_000,t+STEP)), patch("entry_observe.candles", return_value=b):
            with self.assertRaisesRegex(RuntimeError, "deadline"):
                capture("okx")
        with TemporaryDirectory() as temp:
            p = Path(temp)/"record.json"
            save_once(p, record)
            validate = json.loads(p.read_text())
            self.assertEqual(validate, record)
            with self.assertRaises(FileExistsError):
                save_once(p, {})
            self.assertEqual(json.loads(p.read_text()), record)

    def test_history_pages(self):
        t = 1798495200000
        def feed(venue, market, **args):
            end, size = args["after"], args["limit"]
            return [[str(end-i*STEP),"10","11","9","10","1","2","20","1"]
                    for i in range(1,size+1)], end+2000
        with patch("entry_observe._fetch", side_effect=feed) as observed:
            frame = candles("okx", t-120*STEP, t)
        self.assertEqual(observed.call_count, 2)
        self.assertEqual(list(frame.t), list(range(t-120*STEP,t+STEP,STEP)))


if __name__ == "__main__":
    unittest.main()
