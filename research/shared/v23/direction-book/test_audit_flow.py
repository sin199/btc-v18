import gzip
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from audit_flow import verify, write_digest
from flow_signal import decide
from test_flow_signal import BAR, FIRST, book, fixture, trade


def bundle(folder, mirrored=False, outage=False, no_watermark=False):
    paths = {x: folder / x for x in ("issues", "receipts", "streams")}
    for p in paths.values():
        p.mkdir(exist_ok=True)
    books, trades = fixture(mirrored=mirrored)
    trades = [trade(FIRST - 100, 1), *trades, trade(BAR - 450, -1)]
    # These prices deliberately differ greatly. Only their timestamps and
    # sequence validation participate in proving the pre-bar prefix.
    if not no_watermark:
        books.append(book(BAR + 25, mid=40000, seq=books[-1]["seq"] + 6))
        trades.append(dict(trade(BAR + 250, -1, 100), price=35000))
    for i, row in enumerate(trades):
        row["id"] = 3375368000 + i
    raw = dict(begin=FIRST - 3000, end=BAR + 2000, bar=BAR,
               packets={"books": [], "trades-all": []}, failures={})
    recorded = raw["packets"]["books"]
    bid = ask = seq = None
    for row in books:
        new_bid, new_ask = str(row["bid"]), str(row["ask"])
        delta_bid = [[new_bid, "3", "0", "1"]]
        delta_ask = [[new_ask, "5", "0", "1"]]
        if bid and new_bid != bid:
            delta_bid.append([bid, "0", "0", "0"])
        if ask and new_ask != ask:
            delta_ask.append([ask, "0", "0", "0"])
        event = {
            "arg": {"channel": "books", "instId": "BTC-USDT-SWAP"},
            "action": "snapshot" if seq is None else "update",
            "data": [{
                "prevSeqId": -1 if seq is None else seq, "seqId": row["seq"],
                "ts": str(row["t"]), "bids": delta_bid, "asks": delta_ask, "checksum": 0,
            }],
        }
        recorded.append([row["t"] + 7, row["t"] * 10, event])
        bid, ask, seq = new_bid, new_ask, row["seq"]
    recorded = raw["packets"]["trades-all"]
    for j, row in enumerate(trades):
        event = {"arg": {"channel": "trades-all", "instId": "BTC-USDT-SWAP"}, "data": [{
            "instId": "BTC-USDT-SWAP", "tradeId": str(row["id"]), "ts": str(row["t"]),
            "side": "buy" if row["side"] == 1 else "sell", "source": "1" if j == 1 else "0",
            "px": str(row["price"]), "sz": str(row["size"]),
        }]}
        recorded.append([row["t"] + 8, row["t"] * 10, event])
    candidate = decide(BAR, books, trades)
    prior_books, prior_trades = [[x for x in group if x["t"] < BAR] for group in (books, trades)]
    candidate["input"] = {
        "books": len(prior_books), "trades": len(prior_trades),
        "firstBook": prior_books[0]["t"], "lastBook": prior_books[-1]["t"],
        "firstTradeId": prior_trades[0]["id"], "lastTradeId": prior_trades[-1]["id"],
        "enhancedLiquidityPrints": 1,
    }
    if outage or no_watermark:
        if outage:
            raw["packets"]["trades-all"].pop(2)
        candidate = {
            "bar": BAR, "direction": None, "reason": "incomplete_source", "error": "gap",
            "controls": {"flow": None, "trend": None, "price_only": None},
        }
    encoded = gzip.compress(json.dumps(raw).encode(), mtime=0)
    (paths["streams"] / f"{BAR}.json.gz").write_bytes(encoded)
    stream_hash = write_digest(encoded)
    issue = dict(bar=BAR, symbol="BTC-USDT-SWAP", sourceEnd=raw["end"],
                 deviceIssueMs=BAR + 5000, issueAt=BAR + 5030, streamSha256=stream_hash,
                 candidate=candidate)
    receipt = dict(bar=BAR, deviceSavedMs=BAR + 5001, savedExchangeMs=BAR + 5031, valid=True)
    save_issue(folder, issue, receipt)
    return issue, receipt


def save_issue(folder, issue, receipt):
    bi = json.dumps(issue).encode()
    (folder / "issues" / f"{BAR}.json").write_bytes(bi)
    receipt["issueSha256"] = write_digest(bi)
    (folder / "receipts" / f"{BAR}.json").write_text(json.dumps(receipt))


class TestAudit(unittest.TestCase):
    def test_mirror_and_receipt(self):
        for mirror in (False, True):
            with TemporaryDirectory(dir=Path(__file__).parent) as temp:
                folder = Path(temp)
                bundle(folder, mirrored=mirror)
                decision = verify(folder, BAR)
                self.assertEqual(decision["verified"], "candidate")
                self.assertEqual(decision["direction"], -1 if mirror else 1)
                self.assertEqual(decision["pairs"], [2, 2])

    def test_tampered_outputs_and_receipts(self):
        with TemporaryDirectory(dir=Path(__file__).parent) as temp:
            folder = Path(temp)
            issue, receipt = bundle(folder)
            issue["candidate"]["halves"][1]["pairs"][0]["response_bp"] = 17.0
            save_issue(folder, issue, receipt)
            with self.assertRaisesRegex(ValueError, "response_bp"):
                verify(folder, BAR)
            receipt["savedExchangeMs"] = BAR + 90000
            save_issue(folder, issue, receipt)
            with self.assertRaisesRegex(ValueError, "receipt times"):
                verify(folder, BAR)
            receipt["savedExchangeMs"] = BAR + 9000
            save_issue(folder, issue, receipt)
            with self.assertRaisesRegex(ValueError, "calibrated duration"):
                verify(folder, BAR)

    def test_raw_gap_stays_missing(self):
        with TemporaryDirectory(dir=Path(__file__).parent) as temp:
            folder = Path(temp)
            bundle(folder, outage=True)
            self.assertEqual(verify(folder, BAR)["verified"], "missing_source")

    def test_open_tail_cannot_support_candidate(self):
        with TemporaryDirectory(dir=Path(__file__).parent) as temp:
            folder = Path(temp)
            bundle(folder, no_watermark=True)
            self.assertEqual(verify(folder, BAR)["verified"], "missing_source")


if __name__ == "__main__":
    unittest.main()
