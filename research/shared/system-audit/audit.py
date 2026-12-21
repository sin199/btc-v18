"""One common BTC clock. Original decisions only, never use realized labels to select calls."""
import json
from pathlib import Path
import sys
import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
SHARED = HERE.parent
sys.path.insert(0, str(SHARED / "v15-entry-audit"))
from signals import START, D, STEP, ORIGIN, VERS, inputs
from execution import price
from numpy.testing import assert_allclose, assert_array_equal

GRID = np.arange(START, START + 90*D - 12)
W09 = {"PriceArchive": "V18-Price", "Archive": "V19", "Clean": "V19-Clean", "V20": "V20"}
BOARD = {"V15": "V15", "V16": "V16", "V17": "V17.1", "V21": "V21"}
KEY = ["model", "i", "side"]


def clock(i):
    return ORIGIN + (i+1)*STEP


def read_sources(venue):
    grid = pd.read_csv(VERS / "results/decisions.csv.gz")
    grid = grid[grid.venue == venue].set_index("i")
    assert_array_equal(grid.index, GRID)
    versions = ["V15", "V17.1", "V18", "Neutral"]
    if venue == "bn":
        versions.append("V16")
    else:
        assert grid.V16.isna().all()
    assert grid[versions].isin([-1, 0, 1]).all().all()
    fired = grid[versions].reset_index().melt("i", var_name="model", value_name="side")
    fired = fired[fired.side != 0].astype({"side": int})
    v15 = fired[fired.model == "V15"]
    delayed = v15[v15.i < GRID[-1]].copy()
    delayed["i"] += 1
    delayed["model"] = "V15-delay"
    review = fired[fired.model == "V17.1"]
    assert set(zip(review.i, review.side)) <= set(zip(delayed.i, delayed.side))

    data = pd.read_csv(SHARED / "w09-diagnosis/results/calls.csv.gz")
    w = data[(data.venue == venue) & (data.period == "main") & data.policy.isin(W09)].copy()
    w["model"] = w.policy.map(W09)
    assert set(w.model) == set(W09.values())
    assert_array_equal(w.utc, pd.to_datetime(clock(w.i), unit="ms", utc=True).dt.strftime("%Y-%m-%dT%H:%MZ"))
    parts = [fired, delayed, w[KEY]]
    board = None
    if venue == "bn":
        board = pd.json_normalize(json.loads((SHARED / "v21-board/public/compare.json").read_text()))
        board["model"] = board.version.map(BOARD)
        board["i"] = (board.t-ORIGIN)//STEP - 1
        assert_array_equal(clock(board.i), board.t)
        parts.append(board.loc[board.model == "V21", KEY])
    votes = pd.read_csv(SHARED / "v22-recovery/initial/ledger.csv.gz",
                        usecols=["venue", "track", "stamp", "i", "side", "flow30", "flow60"])
    votes = votes[(votes.venue == venue) & (votes.track == "legacy")].sort_values("i")
    assert_array_equal(votes[["i", "side"]], v15[["i", "side"]])
    assert_array_equal(votes.stamp, clock(votes.i))
    return pd.concat(parts, ignore_index=True), votes, board, w


def outcomes(tape, rates, minutes):
    # Price both directions independently on every eligible close, including non-signals.
    base = pd.DataFrame({"i": np.repeat(GRID, 2), "side": np.tile([1, -1], len(GRID))})
    q = price(base, tape, rates, np.zeros(len(base)), f"m{minutes}")
    assert_array_equal(q.t, clock(q.i))
    assert_array_equal(q.entry_t, q.t + STEP)
    assert_array_equal(q.exit_t, q.t + minutes*60_000)
    assert_array_equal(q.entry, tape[q.i+2, 1])
    assert_array_equal(q.exit, tape[q.i+minutes//5, 4])
    assert np.isfinite(q[["funding", "net", "stress"]]).all().all()
    assert_allclose(q.funding[::2], -q.funding[1::2])
    q["other"] = q.net.to_numpy().reshape(-1, 2)[:, ::-1].ravel()
    assert not ((q.net > 0) & (q.other > 0)).any()
    q["room"] = (q.net > 0) | (q.other > 0)
    q["day_room"] = q.groupby("day").room.transform("mean")
    q["wait"] = 10_000*q.side*(q.entry/tape[q.i, 4]-1)
    return q


def check_legacy(x, board, w, minutes):
    def compare(old, mapping):
        new = x[x.model.isin(old.model)].set_index(KEY).sort_index()
        archive = old.set_index(KEY).sort_index()
        assert new.index.equals(archive.index)
        for src, dst in mapping.items():
            assert_allclose(new[src], archive[dst], rtol=1e-10, atol=1e-7)
    if board is not None:
        compare(board, {"entry": "entry", **{c: f"m{minutes}.{c}" for c in ("exit", "gross", "funding", "net")}})
    if minutes == 60:
        compare(w, {"entry": "entry", "exit": "finish", "gross": "gross", "before_funding": "net_bp"})


def summarize(x, venue, minutes, watched):
    for name, calls in x.groupby("model", sort=False):
        for label, a in [("all", calls), ("long", calls[calls.side == 1]), ("short", calls[calls.side == -1])]:
            if a.empty:
                continue
            wins = int((a.net > 0).sum())
            other = int((a.other > 0).sum())
            neither = int((~a.room).sum())
            assert wins + other + neither == len(a)
            yield dict(venue=venue, model=name, minutes=minutes, side=label,
                       sent=len(a), watch=(watched if name == "V22-vote" else 0) if label == "all" else None,
                       right_pct=100*(a.gross > 0).mean(), win=wins, opposite=other, neither=neither,
                       room_pct=100*a.room.mean(), day_room_pct=100*a.day_room.mean(),
                       wait_bp=a.wait.mean(), gross_bp=a.gross.mean(), funding_bp=a.funding.mean(),
                       cost_bp=a.cost.mean(), net_bp=a.net.mean(), stress_bp=a.stress.mean())


def review_effect(x, venue, minutes):
    base = x[x.model == "V15"].set_index("i")
    delayed = x[x.model == "V15-delay"].set_index("i")
    review = x[x.model == "V17.1"].set_index("i")
    assert_array_equal(delayed.side, base.loc[delayed.index-1].side)
    assert_allclose(delayed.loc[review.index].net, review.net)
    before = base.loc[delayed.index-1].net.mean()
    retained = review.net.reindex(delayed.index, fill_value=0)
    dropped = delayed[~delayed.index.isin(review.index)]
    return dict(venue=venue, minutes=minutes, paired=len(delayed), dropped=len(dropped),
                missed_wins=int((dropped.net > 0).sum()), original_bp=before,
                delayed_bp=delayed.net.mean(), kept_per_call_bp=review.net.mean(),
                kept_per_seed_bp=retained.mean(), delay_delta_bp=delayed.net.mean()-before,
                filter_delta_bp=(retained-delayed.net).mean())


def audit():
    totals, pairs = [], []
    for venue in ("bn", "okx"):
        _, _, tape, _, rates = inputs(90, venue)
        base, votes, board, w = read_sources(venue)
        for minutes in (30, 60):
            v = votes[["i"]].assign(model="V22-vote", side=votes[f"flow{minutes}"])
            assert v.side.isin([-1, 0, 1]).all()
            calls = pd.concat([base, v[v.side != 0]], ignore_index=True)
            assert not calls.duplicated(["model", "i"]).any()
            q = outcomes(tape, rates, minutes)
            x = calls.merge(q, on=["i", "side"], how="left", validate="many_to_one")
            assert x.net.notna().all()
            x["before_funding"] = x.net-x.funding
            check_legacy(x, board, w, minutes)
            totals.extend(summarize(x, venue, minutes, int((v.side == 0).sum())))
            pairs.append(review_effect(x, venue, minutes))
    return pd.DataFrame(totals), pd.DataFrame(pairs)


if __name__ == "__main__":
    summary, paired = audit()
    for name, table in (("summary", summary), ("review", paired)):
        table.to_csv(HERE / f"{name}.csv", index=False, float_format="%.6f")
    print(f"Checked clocks, funding, review pairs, W09 and board. Wrote {len(summary)} groups and {len(paired)} pairs.")
