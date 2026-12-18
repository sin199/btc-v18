"""Score a frozen ledger in paired event time, with the calendar retained for inference."""
from argparse import ArgumentParser
from pathlib import Path

import numpy as np
import pandas as pd

from replay7 import DAY, HISTORY, END, RULES, SIZES, read, save

CONTRASTS = ("net", "delta", "tail_delta")
GROUP = ["period", "venue", "delay"]


def tail(x):
    return np.sort(x)[:(len(x)+19)//20].mean()


def summary(b):
    y = b.funded.to_numpy()
    c = np.r_[0., y.cumsum()]
    return dict(n=len(b), mean_bp=y.mean(), net_win=(y > 0).mean(),
                large_loss=(y <= -100).sum(), tail_bp=tail(y),
                drawdown_bp=(np.maximum.accumulate(c)-c).max(),
                ex_top3_bp=np.sort(y)[:-3].mean(), stress_bp=b.stress_funded.mean(),
                adverse_bp=b.adverse_funded.mean(), stop_count=b.last_reason.ne("expiry").sum(),
                gap_count=b.last_reason.eq("gap").sum(), half_count=b.first_qty.eq(.5).sum(),
                fallbacks=b.fallback.sum(), median_dist_bp=(10000*b.dist/b.entry).median())


def attribution(b, ref):
    """All contributions are normalized by the same original count."""
    np.testing.assert_array_equal(b.index, ref.index)
    np.testing.assert_array_equal(b.entry, ref.entry)
    y, base = b.funded, ref.funded
    diff, gross = y-base, b.gross-ref.gross
    change = (b.net-ref.net)-gross
    funding = b.funding-ref.funding
    np.testing.assert_allclose(gross+change+funding, diff, atol=1e-8)
    up, down, large = base > 0, base < 0, base <= -100
    assert (up | down).all()
    return dict(delta_bp=diff.mean(), tail_delta_bp=tail(y)-tail(base),
                winners_bp=diff[up].sum()/len(b), losers_bp=diff[down].sum()/len(b),
                small_losses_bp=diff[down & ~large].sum()/len(b),
                large_losses_bp=diff[large].sum()/len(b),
                better=(diff > 1e-8).sum(), worse=(diff < -1e-8).sum(),
                win_to_loss=(up & (y < 0)).sum(), loss_to_win=(down & (y > 0)).sum(),
                helped_losses=((diff > 1e-8) & down).sum(),
                worsened_losses=((diff < -1e-8) & down).sum(),
                gross_bp=gross.mean(), cost_effect_bp=change.mean(), funding_effect_bp=funding.mean(),
                top3_effect_bp=diff.loc[base.nlargest(3).index].sum()/len(b))


def intervals(b):
    paired = b.pivot(index="t", columns="rule", values="funded")[["atr_stop", "hold"]]
    n = (END-HISTORY)//DAY
    values = paired.to_numpy()
    assert values.shape == (195, 2) and np.isfinite(values).all()
    # Map each date to the two possible decision slots. A missing trade never becomes a zero.
    positions = np.full((n, 2), -1, dtype=int)
    i = paired.index.to_numpy()-HISTORY
    positions[i//DAY, (i%DAY)//(DAY//3)-1] = np.arange(len(i))
    np.testing.assert_array_equal(positions[positions >= 0], np.arange(len(i)))

    def contrast(data):
        a, h = data.T
        return a.mean(), (a-h).mean(), tail(a)-tail(h)

    rng = np.random.default_rng(2107)
    draws = []
    for starts in rng.integers(n, size=(10000, (n+27)//28)):
        days = ((starts[:, None]+np.arange(28)).ravel()[:n]) % n
        selected = positions[days].ravel()
        valid = selected[selected >= 0]
        if len(valid):
            draws.append(contrast(values[valid]))
    assert len(draws) >= 9900
    lo, hi = np.quantile(draws, [1/120, 119/120], axis=0)
    return pd.DataFrame(dict(metric=CONTRASTS, point=contrast(values),
                             lo=lo, hi=hi, valid=len(draws)))


def diagnostics(b, ref, tags):
    when = pd.to_datetime(b.index, unit="ms", utc=True)
    labels = dict(year=when.year, hour=when.hour, side=b.side,
                  adx_rising=b.rising, follow=b.follow)
    for label, values in labels.items():
        for val, g in b.groupby(values):
            y = g.funded
            original = ref.loc[g.index].funded
            yield dict(**tags, axis=label, value=val, n=len(g), wins=(y > 0).sum(),
                       mean_bp=y.mean(), hold_bp=original.mean(), delta_bp=(y-original).mean(),
                       contribution_bp=y.sum()/len(b), stress_contribution_bp=g.stress_funded.sum()/len(b),
                       total_bp=y.sum())


def checks(summary_table, pair_table, ci):
    """Only the registered ATR rule is eligible. All checks are conjunctive."""
    primary = summary_table[summary_table.rule == "atr_stop"].set_index(GROUP)
    effects = pair_table[(pair_table.rule == "atr_stop") & (pair_table.reference == "hold")].set_index(GROUP)
    for r in ci.itertuples():
        yield "bn", "main", "lower_"+r.metric, r.lo
    for v in ("bn", "by"):
        main = primary.loc[("main", v, 5)]
        effect = effects.loc[("main", v, 5)]
        if v == "by":
            yield v, "main", "net", main.mean_bp
            yield v, "main", "delta", effect.delta_bp
            yield v, "main", "tail_delta", effect.tail_delta_bp
        for metric in ("ex_top3_bp", "stress_bp", "adverse_bp"):
            yield v, "main", metric, main[metric]
        yield v, "main", "delayed_bp", primary.loc[("main", v, 10), "mean_bp"]
        yield v, "early", "net", primary.loc[("early", v, 5), "mean_bp"]
        yield v, "early", "delta", effects.loc[("early", v, 5), "delta_bp"]


def run(folder):
    ledger = read(folder/"trades.csv.gz")
    totals, pairs, groups = [], [], []
    for key, block in ledger.groupby(GROUP):
        tags = dict(zip(GROUP, key, strict=True))
        frames = {k: v.set_index("t", verify_integrity=True).sort_index()
                  for k, v in block.groupby("rule")}
        assert set(frames) == set(RULES)
        assert len(frames["hold"]) == SIZES[key[0]]
        for rule in RULES:
            trade = frames[rule]
            label = dict(**tags, rule=rule)
            totals.append(dict(**label, **summary(trade)))
            for base in ("hold", "atr_stop", "trail"):
                if (base == rule or (base == "atr_stop" and rule not in ("lock","trail","half"))
                        or (base == "trail" and rule != "half")):
                    continue
                pairs.append(dict(**label, reference=base, **attribution(trade, frames[base])))
            if rule in ("hold","atr_stop"):
                groups.extend(diagnostics(trade, frames["hold"], label))
    by_rule, paired = pd.DataFrame(totals), pd.DataFrame(pairs)
    assert len(by_rule) == len(RULES)*8
    ci = intervals(ledger.query("period=='main' and venue=='bn' and delay==5"))
    tests = pd.DataFrame(checks(by_rule, paired, ci), columns=["venue","period","test","value_bp"])
    tests["passed"] = tests.value_bp > 0
    for name, table in (("summary",by_rule), ("attribution",paired), ("subgroups",pd.DataFrame(groups)),
                        ("intervals",ci), ("decision",tests)):
        assert not table.isna().any().any()
        save(table, folder/(name+".csv"))


if __name__ == "__main__":
    cli = ArgumentParser(description=__doc__)
    cli.add_argument("folder", type=Path)
    run(cli.parse_args().folder)
