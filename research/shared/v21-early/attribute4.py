"""Reweight the last Half exit to isolate sizing from the trigger change."""
from argparse import ArgumentParser
from pathlib import Path

import numpy as np
import pandas as pd

from replay4 import read, export
from replay import after_cost

KEY = ["venue","t"]


def decomposition(folder):
    trades = read(folder/"trades.csv.gz").query("status=='fill'")
    legs = read(folder/"legs.csv.gz").query("model=='Half'").sort_values("leg")
    half = trades[trades.model=="Half"].set_index(KEY)
    full = trades[trades.model=="Early"].set_index(KEY)
    pd.testing.assert_frame_equal(half[["entry_ms","entry","initial","side","distance"]],
                                  full[["entry_ms","entry","initial","side","distance"]])
    assert half.index.is_unique and (full.moves.eq(0)|half.half.eq(1)).all()
    first = legs.drop_duplicates(KEY).set_index(KEY).loc[half.index]
    last = legs.drop_duplicates(KEY,keep="last").set_index(KEY).loc[half.index]
    assert last.exit_end_ms.eq(half.exit_end_ms).all()
    assert first.reason.eq("target").eq(half.half.eq(1)).all()
    # Price impact is absent. Both actual fees and settlement charges scale by weight.
    def value(leg):
        net = after_cost(half.entry,leg.price,half.side,5,2)
        return net+(leg.funding/leg.weight).where(half.period!="transfer",0.)
    track = value(last)
    def outcome(model):
        return model.funded.where(model.period!="transfer",model.net)
    partial = outcome(half)
    direct = outcome(full)
    np.testing.assert_allclose(partial, first.weight*value(first)+(1-first.weight)*track,atol=1e-7)
    np.testing.assert_allclose(partial[half.half==0],direct[half.half==0],atol=1e-7)
    labels = np.select([half.half.eq(0),full.moves.eq(0)],["no_half","no_move"],"moved")
    data = pd.DataFrame(dict(period=full.period,group=labels,half=partial,track=track,early=direct,
                             initial=full.reason.eq("initial"),sizing=track-partial,trigger=direct-track))
    assert data.notna().all().all()
    return data


def summarize(data):
    for period,all_rows in data.groupby("period",sort=False):
        contributions = []
        for key,g in [*all_rows.groupby("group"),("all",all_rows)]:
            delta = (g.early-g.half).sum()/len(all_rows)
            if key=="all":
                np.testing.assert_allclose(sum(contributions),delta,atol=1e-8)
            contributions.append(delta)
            yield dict(period=period,basis="net" if period=="transfer" else "funded",group=key,
                       count=len(g),early_losses=(g.early<0).sum(),initial_stops=g.initial.sum(),
                       half_bp=g.half.mean(),track1_bp=g.track.mean(),early_bp=g.early.mean(),
                       sizing_bp=g.sizing.mean(),trigger_change_bp=g.trigger.mean(),
                       contribution_bp=delta)


if __name__=="__main__":
    cli = ArgumentParser(description=__doc__)
    cli.add_argument("--results",type=Path,required=True)
    cli.add_argument("--output",type=Path,required=True)
    args = cli.parse_args()
    if not __debug__:
        raise RuntimeError("Enable assertions")
    table = pd.DataFrame(summarize(decomposition(args.results)))
    export(table,args.output)
    print(table.round(3).to_string(index=False))
