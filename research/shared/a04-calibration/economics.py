"""Unit-notional signal economics. No capital compounding or account access."""
import numpy as np


def fills(side, entry, end, fee=5, slip=2):
    a = entry*(1+side*slip/10000)
    z = end*(1-side*slip/10000)
    gross = side*(end/entry-1)*1e4
    net = (side*(z-a)*1e4-fee*(a+z))/entry
    return gross, net


def decompose(gross, net):
    wins = gross > 0
    p = wins.mean()
    w = gross[wins].mean() if wins.any() else np.nan
    loss = -gross[~wins].mean() if (~wins).any() else np.nan
    cost = (gross-net).mean()
    rate = (loss+cost)/(w+loss) if 0 < p < 1 else np.nan
    if np.isfinite(rate):
        assert abs(p*w-(1-p)*loss-cost-net.mean()) < 1e-8
    return dict(n=len(gross), gross_win=p, net_win=(net > 0).mean(), win_bp=w, loss_bp=loss,
                cost_bp=cost, break_even=rate, gap=p-rate, gross_bp=gross.mean(), net_bp=net.mean())


def groups(frame):
    yield "all", frame
    for name in ("event", "profit", "path"):
        yield "high_"+name, frame[frame["high_"+name]]


def economics(frame, b, end_day, audit, venue, phase):
    for group, g in groups(frame):
        tags = dict(venue=venue, phase=phase, group=group)
        record = dict(**tags, total=len(frame), n=len(g), early=g.early.sum(),
                      missed_original=frame.early.sum()-g.early.sum(),
                      early_after5=(g.minutes_before >= 15).sum(),
                      early_after10=(g.minutes_before >= 20).sum())
        if len(g):
            record.update(decompose(g.gross_bp.to_numpy(), g.net_bp.to_numpy()))
            record.update(event=g.event.mean(), direction=g.right.mean(),
                          funded_n=g.funding_known.sum(), funded_bp=g.funded_bp.mean(),
                          gross_magnitude_bp=g.gross_bp.abs().mean(),
                          net_per_original_bp=g.net_bp.sum()/len(frame))
        audit["groups"].append(record)
    for period in ("complete60", "common"):
        g = frame if period == "complete60" else frame[frame.i+48 < end_day*288]
        if g.empty:
            continue
        i = g.i.to_numpy()
        s = g.s.to_numpy()
        for horizon in ([60] if period == "complete60" else [15, 60, 240]):
            exit_price = b[i+horizon//5, 4]
            for delay in (0, 5, 10):
                entry = b[i+1+delay//5, 1]
                for fee, slip in ((5, 2), (2, 0), (10, 5)):
                    gross, net = fills(s, entry, exit_price, fee, slip)
                    tags = dict(venue=venue, phase=phase, period=period, horizon=horizon,
                                delay=delay, fee=fee, slip=slip)
                    audit["horizons"].append(dict(**tags, **decompose(gross, net)))
                    if (fee, slip, delay) != (5, 2, 5):
                        continue
                    trend = np.sign(b[i, 4]-b[i-12, 4])
                    up = fills(1, entry, exit_price)[1]
                    down = fills(-1, entry, exit_price)[1]
                    controls = dict(always_long=up, always_short=down, random=(up+down)/2,
                                    trend=np.where(trend>0, up, np.where(trend<0, down, 0)),
                                    counter=np.where(trend<0, up, np.where(trend>0, down, 0)),
                                    abstain=np.zeros(len(g)))
                    best = max(controls, key=lambda k: controls[k].mean())
                    audit["baselines"].append(dict(**tags, n=len(g), neutral=net.mean(),
                        **{k:v.mean() for k,v in controls.items()}, best=best,
                        delta=net.mean()-controls[best].mean()))
                    if period == "complete60":
                        np.testing.assert_allclose(net, g.net_bp, atol=1e-8)
                        np.testing.assert_allclose(gross, g.gross_bp, atol=1e-8)
