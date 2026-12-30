"""Decide using the magnitude of the relative price shock before assigning any side."""
from pathlib import Path
import json
import sys
import numpy as np
import pandas as pd

from margin_clock.common import M, START, PRIMARY, RECENT, END, CUTS, check, save
from margin_clock.clock import bitcoin, exposure, rank
from margin_clock.model import score
from ..forecast import HERE, data, stack, last_active, quotes, verify

PULSE = HERE/"pulse"
LOOKBACK = 120*1440
START_ID = (PRIMARY-START)//M
RECENT_ID = (RECENT-START)//M
LAST = (END-START)//M
MINIMUM = 4096
BUDGET = 120
QUIET = 60


def process(ids, z, history, ge, valid, reduced, ready, dollar):
    # All arrays include the warmup. Each reason is exclusive, in the order below.
    reason = np.select([~valid, ~reduced, ~ready, ~dollar, history < MINIMUM, z == 0, ge >= BUDGET],
                       ["bar", "range", "position", "price", "warmup", "flat", "rank"], "pending")
    fits = ids+41 <= np.where(ids < RECENT_ID, RECENT_ID, LAST)
    reason[~fits & (reason == "pending")] = "edge"
    k = np.flatnonzero((reason == "pending") & (ids >= START_ID))
    last = -QUIET
    for i in k:
        if ids[i]-last < QUIET:
            reason[i] = "cool"
        else:
            reason[i] = "send"
            last = ids[i]
    return reason


def clock(p, s, m, u, stop=LAST):
    ids = np.arange(START_ID-LOOKBACK+1, stop, 5, dtype=np.int64)
    valid, reduced = bitcoin(p, ids)
    ready, _ = exposure(m, ids, 5)
    dollar, gap, _ = quotes(p, s, u, last_active(u), ids, 0)
    ok = valid & reduced & ready & dollar
    z = np.zeros(len(ids), np.int64)
    z[dollar] = np.rint(1e4*gap["USD"][:, 1]).astype(np.int64)
    # rank never inspects the sign. Count previous absolute ties as competitors.
    history, ge = np.full(len(ids), -1, np.int32), np.full(len(ids), -1, np.int32)
    history[ok], ge[ok] = rank(ids[ok], np.abs(z[ok]))
    reason = process(ids, z, history, ge, valid, reduced, ready, dollar)
    stream = pd.DataFrame(dict(d=START+ids*M, eligible=ok*1, magnitude=np.where(ok, np.abs(z), -1),
                               history=history, ge=ge, reason=reason))
    out = stream[ids >= START_ID].reset_index(drop=True)
    check(not out.reason.eq("pending").any(), "undecided")
    return out


def assign(p, s, m, u, stream):
    issued = stream[stream.reason == "send"].copy().reset_index(drop=True)
    spec = json.loads((HERE/"lock/models.json").read_text())["blocks"]
    preds = []
    check(issued.d.diff().dropna().ge(QUIET*M).all(), "overlap")
    for k, end, coef in zip(CUTS[:-1], CUTS[1:], spec, strict=True):
        rows = issued[issued.d.between(k, end-1)]
        check(coef["block"] == k and len(rows) > 0, "block")
        ids = (rows.d.to_numpy()-START)//M
        ok, gaps, info = quotes(p, s, u, last_active(u), ids, 0)
        check(ok.all() and np.array_equal(info["edge"][:, 0]+M, rows.d), "decision boundary")
        b, x = stack(p, m, ids)
        fits = coef["fits"]
        lead, raw, fx, local = [np.rint(1e4*gaps[tag][:, 1]).astype(np.int64)
                                for tag in ("USD", "Raw", "FX", "Local")]
        check(np.array_equal(np.abs(lead), rows.magnitude) and (lead != 0).all(), "decision amount")
        preds.append(rows.assign(window="primary" if k < RECENT else "recent", block=k,
                                 month=pd.to_datetime(rows.d, unit="ms", utc=True).dt.strftime("%Y-%m"),
                                 h=rows.d-M, z=lead, Lead=np.sign(lead), Reverse=-np.sign(lead),
                                 RawLead=np.sign(raw), FxLead=np.sign(fx), LocalLead=np.sign(local),
                                 B=np.sign(score(b, fits["B"])), X=np.sign(score(x, fits["X"])),
                                 USD=np.sign(score(np.column_stack((x, gaps["USD"])), fits["USD"])),
                                 Fade=-np.sign(b[:, 3]).astype(int), Long=1, Short=-1))
    calls = pd.concat(preds, ignore_index=True)
    check(calls.d.equals(issued.d), "issued order")
    return calls


def run(bars, source, archive, dest):
    verify("BEFORE", "SOURCE", "LOCK", "PULSE_CODE")
    inputs = data(bars, source, archive)
    stream = clock(*inputs)
    calls = assign(*inputs, stream)
    windows = np.where(stream.d < RECENT, "primary", "recent")
    counts = stream.groupby([windows, "reason"]).size().rename("rows").reset_index()
    counts.columns = ["window", "reason", "rows"]
    dest.mkdir()
    save(stream, dest/"screen.csv.gz")
    save(calls, dest/"signals.csv")
    save(counts, dest/"counts.csv")
    print(counts.to_string(index=False))


if __name__ == "__main__":
    run(*map(Path, sys.argv[1:]))
