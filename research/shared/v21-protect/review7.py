"""Post-score diagnostics, with no changes to the signal grid or primary test."""
from argparse import ArgumentParser
from pathlib import Path

import numpy as np
import pandas as pd

from replay7 import RULES, STEP, read, save


def attribution(group):
    tags = group.pivot(index="t",columns="venue",values="follow")
    assert len(tags) == 195 and not tags.isna().any().any()
    status = np.select([tags.bn & tags.by, tags.bn, tags.by], ["both","bn_only","by_only"], "neither")
    rows, cross = [], []
    outcomes = group.pivot(index="t",columns="venue",values="funded")
    assert outcomes.index.equals(tags.index)
    for venue in ("bn","by"):
        v = outcomes[venue]
        for key in np.unique(status):
            s = v[status == key]
            rows.append(dict(venue=venue, follow=key, n=len(s), mean_bp=s.mean(),
                             sum_bp=s.sum(), contribution_bp=s.sum()/len(v)))
        for who in ("bn","by"):
            kept = v[tags[who]]
            cross.append(dict(execution=venue, tags=who, n=len(kept), kept_mean_bp=kept.mean(),
                              per_event_bp=kept.sum()/len(v)))
        assert np.isclose(sum(row["contribution_bp"] for row in rows if row["venue"] == venue),v.mean())
    return pd.DataFrame(rows), pd.DataFrame(cross)


def side_details(group):
    for (venue, rule, side), b in group.groupby(["venue", "rule", "side"]):
        years = pd.to_datetime(b.t, unit="ms", utc=True).dt.year
        for year, frame in [("all", b), *b.groupby(years)]:
            y = np.sort(frame.funded.to_numpy())
            yield dict(venue=venue, rule=rule, side=side, year=year, n=len(y), net_bp=y.mean(),
                       stress_bp=frame.stress_funded.mean(),
                       ex_top3_bp=y[:-3].mean() if len(y) > 3 else np.nan)


def review(g):
    pivot = g.pivot(index=["t","venue"], columns="rule", values="funded")
    raw = g[g.rule == "atr_stop"].set_index(["t","venue"]).sort_index()
    hold = g[g.rule == "hold"].set_index(["t","venue"]).sort_index()
    assert raw.index.equals(pivot.index) and hold.index.equals(pivot.index)
    t = raw.index.get_level_values(0)
    def utc(ms):
        return pd.to_datetime(ms,unit="ms",utc=True).strftime("%Y-%m-%d %H:%M")
    reason = raw.last_reason.map(dict(expiry="到期", stop="触线", gap="跳空"))
    frame = pd.DataFrame({
        "决策UTC": utc(t), "交易所": raw.index.get_level_values(1).map({"bn":"币安","by":"Bybit"}),
        "方向":raw.side.map({1:"多",-1:"空"}), "首五分钟顺向":raw.follow.map({True:"是",False:"否"}),
        "入场UTC":utc(t+STEP), "入场价":raw.entry, "小时ATR14":raw.atr,
        "2ATR初始止损价":raw.entry-raw.side*raw.dist, "2ATR退出原因":reason,
        "2ATR退出所在五分钟线起始UTC":utc(t+(raw.last_i.to_numpy()+1)*STEP),
        "2ATR退出价":raw.last_price, "原到期价":hold.last_price,
        "2ATR相对到期变化_基点":pivot.atr_stop-pivot.hold
    })
    names = ("到期", "固定0.5%", "固定1%", "固定2%", "结构", "2ATR", "移到入场价", "跟踪", "半仓跟踪")
    for key, name in zip(RULES, names, strict=True):
        frame[name+"净基点"] = pivot[key]
    assert len(frame) == 390 and not frame.isna().any().any()
    return frame.round(4)


def run(folder):
    trades = read(folder/"trades.csv.gz")
    main = trades[(trades.period == "main") & (trades.delay == 5)]
    assert main.confirmation_ok.all()
    groups, swap = attribution(main[main.rule=="hold"])
    sides = pd.DataFrame(side_details(main[main.rule.isin(["hold","atr_stop"])]))
    save(groups, folder/"agreement.csv")
    save(swap, folder/"swap.csv")
    save(sides, folder/"directions.csv")
    review(main).to_csv(folder/"review.csv", index=False, encoding="utf-8-sig", mode="x")


if __name__ == "__main__":
    cli = ArgumentParser(description=__doc__)
    cli.add_argument("folder",type=Path)
    run(cli.parse_args().folder)
