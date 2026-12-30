"""Synthetic fixtures are unit tests only. All production evidence comes from public records."""
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
import gzip
import json
import unittest

from . import archive as a, reverse as b
from .common import DAY, M


def event(t, name="BTC-3JAN25-100000-C", side="buy", amt="0.4", **override):
    row = dict(timestamp=t, instrument_name=name, amount=amt, contracts=amt, trade_id="1",
               direction=side, index_price="100000", price="0.011")
    row.update(override)
    return row


def page(folder, lo, hi, rows, more=False):
    doc = dict(testnet=False, usIn=hi*1000, usOut=hi*1000+1, result=dict(has_more=more, trades=rows))
    (folder/f"{lo}_{hi}.json.gz").write_bytes(gzip.compress(json.dumps(doc).encode()))


class ArchiveTest(unittest.TestCase):
    def setUp(self):
        self.now = int(datetime(2025, 1, 1, 8, tzinfo=timezone.utc).timestamp())*1000

    def test_boundary_strike_expiry_mask_directions_and_cap(self):
        h = self.now+M
        raw = [
            event(self.now, "BTC-2JAN25-95000-C", amt="100"),
            event(self.now, "BTC-31JAN25-105000-P", amt="2", side="sell"),
            event(self.now+1, "BTC-2JAN25-100000-C"),
            event(self.now+2, "BTC-1FEB25-100000-C"),
            event(self.now+3, "BTC-3JAN25-105001-C"),
            event(self.now+4, "BTC-3JAN25-94999-C"),
            event(self.now+5, "BTC-3JAN25-100000-C", side="sell"),
            event(self.now+6, "BTC-3JAN25-100000-P"),
        ]
        raw += [event(self.now+7+i, **{flag: "test"}) for i, flag in enumerate(a.FLAGS)]
        for i, r in enumerate(raw):
            r.update(trade_id=str(i+1))
        x = a.blank(h, self.now)
        for record in map(a.normalize, raw):
            a.add(x, record)
        self.assertEqual((x["special"], x["outside_term"], x["outside_strike"]), (6, 2, 2))
        self.assertEqual((x["call_net"], x["put_net"], x["call_sq"], x["put_sq"]),
                         (600000, 600000, 1_160_000_000_000, 1_160_000_000_000))
        self.assertEqual(b.rebuild(h, raw)[1][self.now], x)

    def test_split_boundary_padding_and_zero_minutes(self):
        start = self.now
        h = start+30*M
        mid = (h+start)//2
        with TemporaryDirectory() as tmp:
            path = Path(tmp)
            f = event(start)
            g = event(mid, trade_id="2")
            page(path, start, h, [f], True)
            page(path, start, mid, [f])
            page(path, mid, h, [g])
            page(path, start-1000, h+1000, [event(h, trade_id="3"), g, f, event(start-1, trade_id="4")])
            head, buckets, audit = a.window(path, h)
            self.assertEqual((head["n"], len(audit), sum(r["n"] == 0 for r in buckets)), (2, 3, 28))
            r, _, removed = b.backwards(path, h)
            sha, bars = b.rebuild(h, r)
            self.assertEqual((removed, sha, list(bars.values())), (2, head["sha256"], buckets))
            # A missing page must never be interpreted as a zero-trade minute.
            (path/f"{mid}_{h}.json.gz").unlink()
            with self.assertRaises(FileNotFoundError):
                a.window(path, h)

    def test_bad_page_and_duplicate_rejected(self):
        h = self.now
        with TemporaryDirectory() as tmp:
            p = Path(tmp)
            for events in ([event(h)], [event(h-2), event(h-1)], [event(h-1), event(h-2, trade_id="2")]):
                page(p, h-30*M, h, events)
                with self.assertRaises(ValueError):
                    a.window(p, h)
            page(p, h-1, h, [event(h-1)], True)
            with self.assertRaises(ValueError):
                a.forward(p, h-1, h, [])
            page(p, h-30*M, h, [])
            info, bar, _ = a.window(p, h)
            self.assertEqual((info["n"], sum(r["n"] for r in bar)), (0, 0))


if __name__ == "__main__":
    unittest.main()
