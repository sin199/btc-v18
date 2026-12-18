"""Cross-check event accounting, the reader's wide table and all decision inputs."""
from argparse import ArgumentParser
from math import ceil
from pathlib import Path

import numpy as np
import pandas as pd


def equal(x, y):
    np.testing.assert_allclose(x, y, atol=1e-8, rtol=0)


def verify(folder):
    if not __debug__:
        raise RuntimeError("Enable assertions")

    def load(name):
        return pd.read_csv(folder/name, float_precision="round_trip")

    book = load("trades.csv.gz")
    labels = ["period", "venue", "delay", "rule"]
    groups = book.groupby(labels)
    summary = load("summary.csv").set_index(labels, verify_integrity=True)
    assert len(groups) == len(summary) == 72
    for key, block in groups:
        r = summary.loc[key]
        y = block.sort_values("t").funded
        eq = high = loss = 0.
        for v in y:
            eq += v
            high = max(high, eq)
            loss = max(loss, high-eq)
        assert len(block) == r.n and r.large_loss == (y <= -100).sum()
        equal([r.mean_bp, r.net_win, r.tail_bp, r.drawdown_bp, r.ex_top3_bp,
               r.stress_bp, r.adverse_bp],
              [eq/len(y), (y > 0).mean(), y.nsmallest(ceil(len(y)*.05)).mean(), loss,
               (eq-y.nlargest(3).sum())/(len(y)-3), block.stress_funded.mean(),
               block.adverse_funded.mean()])
    effects = load("attribution.csv")
    assert len(effects) == 96
    for row in effects.itertuples():
        key = (row.period, row.venue, row.delay)
        a, b = (summary.loc[key+(name,)] for name in (row.rule, row.reference))
        equal(row.tail_delta_bp, a.tail_bp-b.tail_bp)
        equal([row.delta_bp, row.losers_bp+row.winners_bp,
               row.large_losses_bp+row.small_losses_bp+row.winners_bp,
               row.gross_bp+row.cost_effect_bp+row.funding_effect_bp], a.mean_bp-b.mean_bp)
    for key, g in load("subgroups.csv").groupby(labels+["axis"]):
        row = summary.loc[key[:-1]]
        assert row.n == g.n.sum()
        equal([g.contribution_bp.sum(), g.stress_contribution_bp.sum()], [row.mean_bp, row.stress_bp])
    for key, g in load("directions.csv").groupby(["venue", "rule", "side"]):
        total, annual = g[g.year == "all"].iloc[0], g[g.year != "all"]
        assert total.n == annual.n.sum()
        equal(total.net_bp, (annual.net_bp*annual.n).sum()/total.n)

    main = book.query("period=='main' and delay==5")
    table = load("review.csv")
    assert len(table) == 390
    compare = main.pivot(index=["t","venue"], columns="rule", values="funded").sort_index()
    t = pd.to_datetime(table["决策UTC"], utc=True).astype("int64")//1_000_000
    np.testing.assert_array_equal(t, compare.index.get_level_values("t"))
    venues = table["交易所"].map({"币安":"bn", "Bybit":"by"})
    np.testing.assert_array_equal(venues, compare.index.get_level_values("venue"))
    ordered = ["hold","fixed50","fixed100","fixed200","struct","atr_stop","lock","trail","half"]
    np.testing.assert_allclose(table.iloc[:, -9:].to_numpy(), compare[ordered].values, atol=5.01e-5, rtol=0)

    masks = main.query("rule=='hold'").pivot(index="t", columns="venue", values="follow")
    hold = compare.hold.unstack("venue")
    for r in load("swap.csv").itertuples():
        flag = masks[r.tags]
        assert r.n == flag.sum()
        equal(hold[r.execution].where(flag,0.).mean(), r.per_event_bp)
    decision = load("decision.csv")
    assert len(decision) == 18 and (decision.passed == (decision.value_bp > 0)).all()
    print("Verified 72 summaries, 96 paired effects, subgroup totals and 390 review rows.")
    print("All registered conditions passed:", bool(decision.passed.all()))


if __name__ == "__main__":
    cli = ArgumentParser(description=__doc__)
    cli.add_argument("folder",type=Path)
    verify(cli.parse_args().folder)
