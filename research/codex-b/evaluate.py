"""Labels and bookkeeping for historical signals, events and simulated fills."""
import numpy as np
import pandas as pd

from features import BAR_MS, D, N, funding_data, lag

HORIZON = 12
TOL = 1e-8
PRIMARY = (5, 5, 2)


def targets(bars):
    ix = np.arange(N - HORIZON)
    close = bars[:, 4]
    entry = bars[ix + 2, 1]
    gross = np.r_[10_000 * (close[ix + HORIZON] / entry - 1), np.full(HORIZON, np.nan)]
    change = 10_000 * (close / lag(close, HORIZON) - 1)
    shock = np.where(abs(change) >= 100 - TOL, np.sign(change), 0)
    first = shock != 0
    for offset in range(1, HORIZON + 1):
        first &= shock != lag(shock, offset)
    end = np.flatnonzero(first & (np.arange(N) >= 2 * HORIZON))
    sides = shock[end].astype(int)
    start = end - HORIZON
    path = close[start[:, None] + np.arange(1, HORIZON + 1)] / close[start, None] - 1
    threshold = start + 1 + (10_000 * sides[:, None] * path >= 25 - TOL).argmax(axis=1)
    ev = pd.DataFrame(dict(i=end, first=threshold, side=sides))
    labels = np.zeros((N, 2), dtype=bool)
    for position, first_cross, side in ev.itertuples(index=False, name=None):
        prior = eligible(position, first_cross, side, bars)
        labels[prior, 0 if side == 1 else 1] = True
    return gross, labels, ev


def eligible(end, first_cross, side, bars):
    prior = np.arange(end - HORIZON, min(end - 1, first_cross))
    finish = bars[end, 4]
    close_space = 10_000 * side * (finish / bars[prior, 4] - 1)
    entry_space = 10_000 * side * (finish / bars[prior + 2, 1] - 1)
    return prior[(close_space >= 75 - TOL) & (entry_space >= 50 - TOL)]


def events_in_range(ev, start, stop):
    return ev.loc[(ev.i >= start * D + HORIZON) & (ev.i < stop * D)].copy()


def match(events, alerts, bars):
    """Greedy matching, earliest eligible alert per event and no reuse."""
    events = events.copy()
    matched = np.zeros(len(events), dtype=bool)
    leads = np.full(len(events), np.nan)
    hits = {}
    by_time = dict(zip(alerts.i, alerts.side))
    for j, (i, first, side) in enumerate(events.itertuples(index=False, name=None)):
        for clock in eligible(i, first, side, bars):
            if clock not in hits and by_time.get(clock) == side:
                hits[clock] = i
                matched[j] = True
                leads[j] = 5 * (i - clock)
                break
    events["hit"] = matched
    events["lead_min"] = leads
    events["alert_i"] = events.i - events.lead_min / 5
    alerts["event_i"] = alerts.i.map(hits)
    alerts["hit"] = alerts.event_i.notna()
    return events


def fills(bars, i, side, delay, fee, slippage):
    entry = bars[i + 1 + delay // 5, 1]
    exit_price = bars[i + HORIZON, 4]
    slipped_entry = entry * (1 + side * slippage / 10_000)
    slipped_exit = exit_price * (1 - side * slippage / 10_000)
    # All PnL and fees per unit of unslipped entry notional, in bps.
    gross = 10_000 * side * (exit_price / entry - 1)
    net = 10_000 * side * (slipped_exit - slipped_entry) / entry
    net -= fee * (slipped_exit + slipped_entry) / entry
    return entry, exit_price, gross, net


def funding_adjustments(venue, bars, i, side, entry):
    funding = funding_data(venue)
    start = bars[i + 2, 0]
    stop = bars[i + HORIZON, 0] + BAR_MS
    times = funding.ts_ms.to_numpy()
    # Scheduled slots from both archives use the 00/08/16 UTC grid. Source timestamps
    # can drift by milliseconds, so match by slot. Endpoints in the same slot are
    # assigned to the closing position, with positions opening at the slot excluded.
    interval = 8 * 3_600_000
    slots = ((times + 1000) // interval * interval).astype("int64")
    if (np.abs(slots - times) > 1000).any() or (np.diff(slots) <= 0).any():
        raise ValueError(f"Unexpected funding settlement schedule on {venue}")
    next_slot = (start // interval + 1) * interval
    touches = next_slot <= stop
    ix = np.searchsorted(slots, next_slot)
    ix = np.minimum(ix, len(slots) - 1)
    known = slots[ix] == next_slot
    marks = funding.mark.to_numpy()[ix]
    approx = bars[np.clip(((next_slot - bars[0, 0]) // BAR_MS - 1).astype(int), 0, N - 1), 4]
    marks = np.where(np.isfinite(marks), marks, approx)
    charge = 10_000 * -side * funding.rate.to_numpy()[ix] * marks / entry
    return np.where(touches, np.where(known, charge, np.nan), 0.), touches


def ledger(venue, bars, picks):
    picks = picks.copy()
    i, side = picks.i.to_numpy(dtype=int), picks.side.to_numpy(dtype=int)
    entry, finish, gross, net = fills(bars, i, side, *PRIMARY)
    picks["ts_ms"] = bars[i, 0].astype("int64") + BAR_MS
    picks["close"] = bars[i, 4]
    picks["entry"] = entry
    picks["exit"] = finish
    picks["correct"] = side * (finish - bars[i, 4]) > 0
    picks["delayed_correct"] = gross > 0
    picks["gross_bp"] = gross
    picks["net_bp"] = net
    picks["funding_bp"], picks["crosses_funding"] = funding_adjustments(venue, bars, i, side, entry)
    picks["net_funding_bp"] = picks.net_bp + picks.funding_bp

    next_open = -1
    kept = np.zeros(len(i), dtype=bool)
    for j, index in enumerate(i):
        if index + 2 >= next_open:
            kept[j] = True
            next_open = index + HORIZON + 1
    picks["nonoverlap"] = kept
    return picks


def ratio(numerator, denominator):
    return numerator / denominator if denominator else np.nan


def summary(alerts, events):
    n = len(alerts)
    hits = int(alerts.hit.sum())
    captured = int(events.hit.sum())
    if captured != hits:
        raise ValueError("Alert and event matches diverged")
    sequential = alerts[alerts.nonoverlap]
    return dict(
        alerts=n, events=len(events), hits=hits, recall=ratio(hits, len(events)),
        miss_rate=ratio(len(events) - hits, len(events)), false_alarm_rate=ratio(n - hits, n),
        early_f1=ratio(2 * hits, n + len(events)),
        lead_min=events.lead_min.median() if captured else np.nan,
        correct=int(alerts.correct.sum()), accuracy=alerts.correct.mean(),
        direction_error=1 - alerts.correct.mean(), delayed_accuracy=alerts.delayed_correct.mean(),
        gross_bp=alerts.gross_bp.mean(), net_bp=alerts.net_bp.mean(),
        funding_crosses=int(alerts.crosses_funding.sum()), funding_unknown=int(alerts.funding_bp.isna().sum()),
        funded_net_bp=alerts.net_funding_bp.mean(), net_positive=(alerts.net_bp > 0).mean(),
        nonoverlap_alerts=len(sequential), nonoverlap_net_bp=sequential.net_bp.mean(),
        nonoverlap_sum_bp=sequential.net_bp.sum(),
    )


def bootstrap_weights(days):
    rng = np.random.default_rng(183101)
    starts = rng.integers(0, days, size=(3000, (days + 6) // 7))
    draw = ((starts[:, :, None] + np.arange(7)) % days).reshape(3000, -1)[:, :days]
    weights = np.zeros((len(draw), days))
    np.add.at(weights, (np.arange(len(draw))[:, None], draw), 1)
    return weights


def intervals(alerts, events, day, weights):
    def estimates(frame, column):
        offset = frame.i.to_numpy() // D - day
        total = weights @ np.bincount(offset, weights=frame[column].to_numpy(), minlength=weights.shape[1])
        count = weights @ np.bincount(offset, minlength=weights.shape[1])
        return np.divide(total, count, out=np.full(len(total), np.nan), where=count > 0)

    return estimates(alerts, "net_bp"), estimates(events, "hit")


def bounds(values):
    finite = values[np.isfinite(values)]
    return np.quantile(finite, [.025, .975]) if finite.size else [np.nan, np.nan]
