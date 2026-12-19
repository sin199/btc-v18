"""Read-only test of the already published PD-07 historical artifacts; no fetching."""
import argparse
from collections import Counter
import csv
from datetime import datetime, timezone
import hashlib
from pathlib import Path
import struct
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from warning.score import F, Policy, classify, minute_groups, path, event_pool
from evaluate import events as legacy_events

HASHES = {
    "ledger.csv": "2335fb7f5c050f391a97785392cf247f61ef5f75c01e4ae3ec975ebc3c3e71a6",
    "review.csv": "dfcda10eadbb40c36330137b67671c6fb9a0e34445fd2abc4a5b8276db4b48e9",
    "minutes.csv": "331dfbe0e085affa7a4d998c3e9c4c9df9c5015e78b305a70601acfdc0497efe",
    "details.csv": "4cfe162793a7ebf4e8c7cc926995fcf507ecb3e58d678ffbfe278e360585bbc0",
    "binance.bin": "b6459caaea1f3a2dd162b1b13cc083129e080229901d9a81e201bd9b0fa3ee5f",
    "okx.bin": "5c453132c79422a9dd58ff3800177fc7affdaddfd93f758fbc6e97681c538e82",
}


def verify(p):
    raw = p.read_bytes()
    if hashlib.sha256(raw).hexdigest()!=HASHES[p.name]:
        raise ValueError("source hash mismatch: "+str(p))
    return raw


def rows(p):
    return list(csv.DictReader(verify(p).decode().splitlines()))


def key(r):
    return r["venue"], r["start"], int(r["i"])


def check(root, archive):
    if not __debug__:
        raise RuntimeError("run with assertions enabled")
    ledger, review, details = [rows(root/n) for n in ("ledger.csv","review.csv","details.csv")]
    minutes = minute_groups([dict(venue=r["venue"], bar_ms=int(r["bar_ms"]), t=int(r["t"]),
                                   **{k:float(r[k]) for k in "ohlc"})
                             for r in rows(root/"minutes.csv")])
    # All 1,021 published rows: verify keys, the uncertainty-only refinement mapping
    # and aggregate counts. This is a ledger check, not a raw 2025 candle reconstruction.
    old, new, changes = [{key(r):r for r in xs} for xs in (ledger,review,details)]
    assert len(old)==len(new)==len(ledger)==len(review)==1021 and old.keys()==new.keys()
    assert len(changes)==len(details)==119
    assert set(changes)=={k for k,r in old.items() if r["state"] in ("both","uncertain")}
    assert sum(int(r["close_y"])!=0 for r in ledger)==276
    assert sum(int(r["late_y"])!=0 for r in ledger)==118
    assert sum(int(r["y"])!=0 for r in ledger)==58
    assert sum(int(r["target"])!=0 for r in review)==100
    assert sum(int(r["target"])!=0 and r["target"]==r["touch"] for r in review)==56
    assert sum(int(r["target"])!=0 and r["target"]==r["original"] for r in review)==56
    assert Counter(r["refined"] for r in review)==Counter(
        early=100,fast=434,reversal=156,small=287,quiet=15,uncertain=18,both=11)
    for k,r in old.items():
        expected = changes[k]["status"] if k in changes else r["state"]
        assert new[k]["refined"]==expected
    print("Published ledger: 1021 rows; close=276 latest=118 conservative=58 refined=100; "
          "direction 56/100 both methods; 119 ambiguity rows, 29 remain unresolved.")
    # Original 2026 price archives available and independently pinned in MAP-01.
    # No claims about raw rescan of the 506 earlier-year decisions.
    rescans = Counter()
    for venue,name,count in (("bn","binance.bin",10),("okx","okx.bin",9)):
        raw = verify(archive/name)
        bars = {int(r[0]):dict(zip("ohlcv",r[1:6])) for r in struct.iter_unpack("<"+"d"*count,raw)}
        assert len(bars)==105120
        # MAP-01 exact 90-day event universe, independent of direction/alert input.
        lo, hi = [int(datetime.fromisoformat(d).replace(tzinfo=timezone.utc).timestamp()*1000)
                  for d in ("2026-09-17","2026-12-16")]
        period = {t:b for t,b in bars.items() if lo-12*F<=t<hi}
        ev, gaps = event_pool(period,venue,lo,hi,{})
        original = legacy_events(period,lo+12*F,hi)
        assert not gaps and [(x["t"],x["side"]) for x in ev]==[(x["t"],x["side"]) for x in original]
        assert len(ev)=={"bn":256,"okx":259}[venue]
        print(f"MAP-01 {venue}: {len(ev)} identical event keys; 0 unknown endpoints.")
        for k,r in old.items():
            if k[:2]!=(venue,"2025-12-16"):
                continue
            t = int(r["decision_ms"])-F
            at = t+F+15000
            coarse, closing = path(bars,venue,t),path(bars,venue,t,closes=True)
            refined = path(bars,venue,t,minutes if k in changes else {})
            assert classify(coarse,at,Policy())==r["state"], (k,coarse,r)
            close_target = closing["first_side"] if classify(closing,at,Policy())=="early" else 0
            assert close_target==int(r["close_y"])
            assert (coarse["first_side"] if classify(coarse,at,Policy())=="early" else 0)==int(r["y"])
            assert (refined["first_side"] if classify(refined,at,Policy())=="early" else 0)==int(new[k]["target"])
            assert classify(refined,at,Policy())==new[k]["refined"], (k,refined,new[k])
            assert coarse["expansion_side"]==int(r["expansion"])
            if k in changes:
                d=changes[k]
                assert refined["resolution"]=="1m" and refined["refinement"]=="verified"
                assert refined["first_side"]==int(d["first"])
                assert refined["lower_ms"]-at==int(d["lower"])*1000
                assert refined["upper_ms"]-at==int(d["upper"])*1000
                rescans["refinements"]+=1
            rescans["rows"]+=1
            rescans["close"]+=classify(closing,at,Policy())=="early"
            rescans["coarse"]+=classify(coarse,at,Policy())=="early"
            rescans["refined"]+=classify(refined,at,Policy())=="early"
    assert rescans["rows"]==515 and rescans["refinements"]==62
    assert rescans["coarse"]==27 and rescans["refined"]==48
    print("2026 raw OHLC + minute rescan:", dict(rescans))
    print("2025: 506 published ledger rows checked; raw 5m archive not included in this test.")


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("pd_artifacts",type=Path)
    p.add_argument("archive_dir",type=Path)
    a=p.parse_args()
    check(a.pd_artifacts,a.archive_dir)
