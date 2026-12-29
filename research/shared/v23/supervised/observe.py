"""Save a V23 observation, then verify its conditional entry after maturity."""
import argparse
import json
import os
from pathlib import Path
import sys
from tempfile import NamedTemporaryFile

import numpy as np
import pandas as pd

from core import COLS, EPS, H, HERE, STEP, SYMBOL, digest
from labels import outcomes
from predict import check_open, latest

sys.path.insert(0, str(HERE.parent/"forward"))
from feeds import FeedError, _clock, _fetch, _integer, _positive, settlement

HISTORY_BARS = 1152


def candles(venue, start, end):
    """Exact closed range indexed by close timestamp, inclusive."""
    rows = {}
    cursor = end
    while cursor >= start:
        size = min(100, (cursor-start)//STEP+1)
        if venue == "okx":
            data, _ = _fetch(venue, "market/history-candles", instId=SYMBOL[venue],
                             bar="5m", after=cursor, limit=size)
        else:
            data, _ = _fetch(venue, "v1/klines", symbol=SYMBOL[venue], interval="5m",
                             endTime=cursor-1, limit=size)
        block = {}
        for item in data:
            if not isinstance(item, list) or len(item) < (9 if venue == "okx" else 8):
                raise FeedError("Malformed candle")
            t = _integer(item[0])+STEP
            if t in block:
                raise FeedError("Duplicate candle")
            if venue == "okx":
                if item[8] != "1":
                    raise FeedError("Unconfirmed candle")
            elif _integer(item[6]) != t-1:
                raise FeedError("Invalid close time")
            o, hi, lo, c = map(_positive, item[1:5])
            v = _positive(item[6 if venue == "okx" else 5])
            if not lo <= min(o, c) <= max(o, c) <= hi:
                raise FeedError("Invalid OHLC")
            block[t] = (t, o, hi, lo, c, v)
        if sorted(block) != list(range(cursor-(size-1)*STEP, cursor+1, STEP)):
            raise FeedError("Closed candle page is incomplete or discontinuous")
        rows.update(block)
        cursor = min(block)-STEP
    return pd.DataFrame([rows[t] for t in sorted(rows)], columns=COLS).assign(venue=venue)


def capture(venue):
    started = _clock(venue)
    t = (started//STEP)*STEP
    b = candles(venue, t-(HISTORY_BARS-1)*STEP, t)
    decision = latest(venue, b, _clock(venue))
    checked = _clock(venue)
    if not decision["observed_ms"] <= checked < t+STEP:
        raise FeedError("Inference crossed the plan deadline")
    return dict(schema=1, started_ms=started, saved_after_ms=checked,
                weights_sha256=digest(HERE/"frozen"/f"{venue}.json"), decision=decision,
                candles=b[COLS].to_dict(orient="records"))


def verify_capture(record):
    s = record["decision"]
    venue, t = s["venue"], s["t"]
    if record["schema"] != 1 or venue not in SYMBOL:
        raise ValueError("Unexpected record schema or market")
    if record["weights_sha256"] != digest(HERE/"frozen"/f"{venue}.json"):
        raise ValueError("Frozen weights differ from the recorded weights")
    if not t <= record["started_ms"] <= s["observed_ms"] <= record["saved_after_ms"] < t+STEP:
        raise ValueError("Inconsistent observation times")
    b = pd.DataFrame(record["candles"], columns=COLS).assign(venue=venue)
    if latest(venue, b, s["observed_ms"]) != s:
        raise ValueError("Recorded decision does not reproduce")


def assess(record, path, anchor):
    s = record["decision"]
    side, t, venue = s["side"], s["t"], s["venue"]
    if not path.venue.eq(venue).all() or not np.array_equal(path.t, t+np.arange(1, H+1)*STEP):
        raise ValueError("Requires twelve consecutive future candles on the same venue")
    ref = s["plan"]["reference"]
    change = path.close.to_numpy()-ref
    hits = np.flatnonzero(np.abs(change) >= ref*.0035-EPS)
    first = int(hits[0]+1) if len(hits) else None
    first_side = int(np.sign(change[first-1])) if first else None
    direction_hit = bool(first is not None and first >= 3 and first_side == side)
    out = dict(status="awaiting_open_evidence", first_35_bar=first, first_35_side=first_side,
               early_direction_hit=direction_hit,
               observed_lead_minutes=(t+first*STEP-record["saved_after_ms"])/60000 if first else None)
    if anchor is None:
        return out
    opened = t+STEP
    if not (anchor["previous_t"] < opened <= anchor["t"] <= opened+15_000
            and anchor["previous_trade_id"]+1 == anchor["trade_id"]
            and abs(anchor["price"]-path.open.iloc[1]) <= EPS):
        out["status"] = "open_evidence_mismatch"
        return out
    result = check_open(s, venue, path.iloc[0].to_dict(), anchor["price"], opened)
    historical = pd.DataFrame(record["candles"][-3:], columns=COLS)
    y = outcomes(pd.concat([historical, path[COLS]], ignore_index=True))[side]
    if result != y["why"][2]:
        raise ValueError("Recorded plan and frozen fill rule disagree")
    out.update(status=result, open_trade=anchor, joint_hit=False)
    if result == "filled":
        target_first = bool(y["win"][2])
        out.update(entry_price=anchor["price"], exit_price=float(y["exit"][2]),
                   exit_t=t+int(y["offset"][2])*STEP, exit_reason=str(y["reason"][2]),
                   target_first=target_first, joint_hit=direction_hit and target_first)
    return out


def verify_outcome(record):
    verify_capture(record)
    s = record["decision"]
    venue, end = s["venue"], s["t"]+H*STEP
    if not s["side"]:
        return {"status": "watch"}
    if _clock(venue) < end:
        return {"status": "pending_maturity", "due_ms": end}
    path = candles(venue, s["t"]+STEP, end)
    return assess(record, path, settlement(venue, s["t"]+STEP))


def confirm_entry(record):
    """Check a previously saved plan while the one opening window is still fresh."""
    verify_capture(record)
    s = record["decision"]
    if not s["side"]:
        return {"status": "watch"}
    venue, opened = s["venue"], s["t"]+STEP
    now = _clock(venue)
    if now < opened:
        return {"status": "pending_open", "open_ms": opened}
    if now > opened+15_000:
        return {"status": "opening_window_elapsed"}
    waiting = candles(venue, opened, opened).iloc[0].to_dict()
    anchor = settlement(venue, opened)
    checked = _clock(venue)
    if checked > opened+15_000:
        return {"status": "opening_window_elapsed"}
    if anchor is None:
        return {"status": "awaiting_open_evidence"}
    result = check_open(s, venue, waiting, anchor["price"], opened)
    return dict(status="entry_confirmed" if result == "filled" else result,
                open_trade=anchor, checked_ms=checked)


def save_once(path, record):
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=path.parent, mode="w", encoding="utf-8") as file:
        json.dump(record, file, ensure_ascii=False, allow_nan=False, sort_keys=True, separators=(",", ":"))
        file.write("\n")
        file.flush()
        # Publish the whole record without replacing an earlier observation.
        os.link(file.name, path)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="mode", required=True)
    now = sub.add_parser("capture")
    now.add_argument("venue", choices=SYMBOL)
    now.add_argument("--output", type=Path, required=True)
    check = sub.add_parser("check")
    check.add_argument("capture", type=Path)
    check.add_argument("--output", type=Path)
    entry = sub.add_parser("entry")
    entry.add_argument("capture", type=Path)
    entry.add_argument("--output", type=Path)
    args = parser.parse_args()
    unresolved = {"pending_maturity", "pending_open", "opening_window_elapsed",
                  "awaiting_open_evidence", "open_evidence_mismatch"}
    try:
        if args.mode == "capture":
            record = capture(args.venue)
            t = record["decision"]["t"]
            path = args.output/f"{args.venue}-{t}.json"
            save_once(path, record)
            result = dict(file=str(path), **record["decision"])
        else:
            record = json.loads(args.capture.read_text())
            result = confirm_entry(record) if args.mode == "entry" else verify_outcome(record)
            if args.output and result["status"] not in unresolved:
                save_once(args.output, dict(capture_sha256=digest(args.capture), **result))
        print(json.dumps(result, ensure_ascii=False, allow_nan=False, indent=2))
    except (FeedError, ValueError, FileExistsError) as exc:
        parser.exit(2, f"{exc}\n")


if __name__ == "__main__":
    main()
