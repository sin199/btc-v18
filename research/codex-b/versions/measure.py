"""Common execution assumptions, opportunity matching and paired comparisons."""
import json
from itertools import product

import numpy as np
import pandas as pd

from signals import BAR_MS, D, HERE, RESEARCH, START, STOP, T
from features import funding_data
from score import cold, events, ledger, pairing, ratio


def possible_bars(row, bars):
    i = np.arange(row.e - 12, min(row.e - 1, row.first))
    left = row.d * (row.end / bars[i, 4] - 1) * 1e4
    delayed = row.d * (row.end / bars[i + 2, 1] - 1) * 1e4
    return i[(left >= 75 - 1e-8) & (delayed >= 50 - 1e-8)]

COSTS = [(5, 2), (2, 0), (10, 0), (10, 5)]
SLICES = {'all': 0, 'long': 1, 'short': -1}


def settlement(venue, bars, entry_i, exit_ms, side, price):
    # Settlement grid in this archive is 00/08/16 UTC. Open boundary excluded, close included.
    last = pd.read_csv(HERE / 'last-funding.csv')
    table = pd.concat([funding_data(venue), last[last.venue == venue]], ignore_index=True)
    step = 8 * 3600000
    slots = np.rint(table.ts_ms.to_numpy() / step).astype('int64') * step
    assert (abs(slots - table.ts_ms) <= 1000).all() and (np.diff(slots) == step).all()
    mark_i = ((slots - T) // BAR_MS - 1).clip(0, len(bars) - 1)
    mark = table.mark.fillna(pd.Series(bars[mark_i, -1])).to_numpy()
    cumulative = np.r_[0., np.cumsum(table.rate.to_numpy() * mark)]
    opened = bars[entry_i, 0].astype('int64')
    before = np.searchsorted(slots, opened, side='right')
    after = np.searchsorted(slots, exit_ms, side='right')
    known = after - before == (exit_ms // step - opened // step)
    cash = -side * 1e4 * (cumulative[after] - cumulative[before]) / price
    return np.where(known, cash, np.nan)


def net_bp(entry, finish, side, fee, slip):
    filled_entry = entry * (1 + side * slip / 1e4)
    filled_exit = finish * (1 - side * slip / 1e4)
    return (side * 1e4 * (filled_exit - filled_entry) - fee * (filled_exit + filled_entry)) / entry


def outcomes(venue, bars, i, side, horizon, delay=5, fee=5, slip=2):
    entry_i = i + 1 + delay // 5
    entry = bars[entry_i, 1]
    finish = bars[i + horizon, 4]
    close = bars[i, 4]
    gross = side * (finish / entry - 1) * 1e4
    net = net_bp(entry, finish, side, fee, slip)
    exit_ms = bars[i + horizon, 0].astype('int64') + BAR_MS
    funding = settlement(venue, bars, entry_i, exit_ms, side, entry)
    return pd.DataFrame(dict(i=i, s=side, close=close, entry=entry, finish=finish,
                             right=side * (finish - close) > 0, delayed=gross > 0,
                             gross=gross, net=net, funding=funding, funded=net + funding))


def performance(group):
    return dict(n=len(group), correct=group.right.sum(), accuracy=group.right.mean(),
                delayed_accuracy=group.delayed.mean(), gross_bp=group.gross.mean(),
                net_bp=group.net.mean(), positive=(group.net > 0).mean(),
                funding_missing=group.funding.isna().sum(), funded_bp=group.funded.mean())


def classify_alerts(bars, g, ev):
    # A missed event and a false alert have different denominators. Assign one cause per row.
    i = g.i.to_numpy()
    side = g.s.to_numpy()
    tags = np.full(len(g), 'no_event', dtype=object)
    for event in ev.itertuples():
        window = (event.e - i >= 2) & (event.e - i <= 12)
        same = side == event.d
        tags[window & ~same & (tags == 'no_event')] = 'opposite'
        aligned = window & same
        tags[aligned] = 'late'
        before = aligned & (i < event.first)
        tags[before] = 'space'
        enough = before & (side * (event.end / bars[i, 4] - 1) * 1e4 >= 75 - 1e-8)
        tags[enough] = 'delay'
        tags[enough & (side * (event.end / bars[i + 2, 1] - 1) * 1e4 >= 50 - 1e-8)] = 'duplicate'
    tags[g.hit] = 'hit'
    return tags


def score_calls(venue, name, stream, bars, ev, missing, tables):
    i = np.flatnonzero(stream[START:STOP]) + START
    s = stream[i].astype(int)
    g = ledger(bars, i, s)
    matched = pairing(bars, ev, g)
    tags = classify_alerts(bars, g, matched)
    keys = dict(venue=venue, method=name)
    # score.ledger has V18's original costs. Only the strict matches are carried forward.
    result = outcomes(venue, bars, i, s, 12)
    result['day'] = i // D
    result['hit'] = g.hit
    result['event_ms'] = g.hitT.astype('Int64')
    result['reason'] = tags
    result['ts_ms'] = bars[i, 0].astype('int64') + BAR_MS
    short = outcomes(venue, bars, i, s, 6)
    for col in ('finish', 'right', 'delayed', 'gross', 'net', 'funded'):
        result[col + '30'] = short[col]
    tables['alerts'].append(result.assign(**keys))
    tables['events'].append(matched[['e', 'd', 't', 'first', 'hit', 'hitT', 'hitLead', 'reason']].assign(**keys))
    for label, sign in SLICES.items():
        mask = s == sign if sign else np.ones(len(s), bool)
        event_mask = matched.d == sign if sign else np.ones(len(matched), bool)
        ne = int(event_mask.sum())
        hits = int(g.hit[mask].sum())
        assert hits == int(matched.hit[event_mask].sum())
        nt = int(mask.sum())
        tables['summary'].append(dict(
            **keys, side=label, **performance(result[mask]), accuracy30=short.right[mask].mean(),
            net30_bp=short.net[mask].mean(), events=ne, hits=hits,
            observe=STOP - START - nt - missing if not sign else None,
            missing=missing if not sign else None,
            recall=ratio(hits, ne), miss_rate=ratio(ne - hits, ne), false_alarm=ratio(nt - hits, nt),
            f1=ratio(2 * hits, ne + nt), median_lead=matched.loc[event_mask & matched.hit, 'hitLead'].median()
            if hits else np.nan))
        for delay, (fee, slip), h in product((0, 5, 10), COSTS, (6, 12)):
            entry = bars[i[mask] + 1 + delay // 5, 1]
            finish = bars[i[mask] + h, 4]
            net = net_bp(entry, finish, s[mask], fee, slip)
            tables['stress'].append(dict(**keys, side=label, delay=delay, fee=fee, slip=slip,
                                         minutes=5 * h, n=nt, net_bp=net.mean() if nt else np.nan))
    for day in (275, 305, 335):
        a = result[result.day.between(day, day + 29)]
        e = matched[matched.day.between(day, day + 29)]
        tables['periods'].append(dict(**keys, day=day, **performance(a), events=len(e),
                                      hits=e.hit.sum(), recall=e.hit.mean(), alert_hits=a.hit.sum()))
    return result, matched


def paired_tests(venue, pairs, tables):
    rng = np.random.default_rng(181617)
    starts = rng.integers(0, 90, (10000, 13))
    draw = ((starts[:, :, None] + np.arange(7)) % 90).reshape(10000, -1)[:, :90]
    w = np.zeros((10000, 90))
    np.add.at(w, (np.arange(len(w))[:, None], draw), 1)

    def daily(rows, col=None):
        weight = None if col is None else rows[col].to_numpy()
        return w @ np.bincount(rows.day - 275, weights=weight, minlength=90)

    def metrics(name):
        a, e = pairs[name]
        n = daily(a)
        net = np.divide(daily(a, 'net'), n, out=np.full(len(n), np.nan), where=n > 0)
        f1 = 2 * daily(a, 'hit') / (n + daily(e))
        return {'net_bp': (a.net.mean(), net), 'f1': (2 * a.hit.sum() / (len(a) + len(e)), f1)}

    base, joint = metrics('V18'), metrics('Combined')
    for key, (value, samples) in joint.items():
        diff = samples - base[key][1]
        lo, hi = np.nanquantile(diff, [.00625, .99375])
        valid = np.isfinite(diff).sum()
        tables['tests'].append(dict(venue=venue, metric=key, base=base[key][0],
                                    combined=value, delta=value - base[key][0], lo=lo, hi=hi,
                                    valid=valid, improved=valid >= 9900 and lo > 0))


def compare(venue, streams, bars, contexts, ready, tables):
    ev = events(bars)
    ev['eligible_bars'] = [len(possible_bars(r, bars)) for r in ev.itertuples()]
    pairs = {}
    requires_scores = {'V18', 'Neutral', 'V18_4h', 'V18_live16', 'Cut95', 'NoCooldown', 'SideCooldown'}
    for name, stream in streams.items():
        missing = int((~ready[START:STOP]).sum()) if name in requires_scores else 0
        pairs[name] = score_calls(venue, name, stream, bars, ev, missing, tables)
    base, anchor = pairs['V18']
    assert base.funding.notna().all()
    for name, (a, e) in pairs.items():
        for label, sign in SLICES.items():
            sel = e.d == sign if sign else np.ones(len(e), bool)
            shared = sel & e.hit & anchor.hit
            earlier = shared & (e.hitLead > anchor.hitLead)
            tables['overlap'].append(dict(
                venue=venue, method=name, side=label, events=sel.sum(),
                both=shared.sum(), earlier=earlier.sum(), same=(shared & (e.hitLead == anchor.hitLead)).sum(),
                new=(sel & e.hit & ~anchor.hit).sum(), lost=(sel & ~e.hit & anchor.hit).sum(),
                neither=(sel & ~e.hit & ~anchor.hit).sum()))
        for kind, frame in [('alerts', a), ('events', e)]:
            for reason, subset in frame.groupby('reason'):
                tables['causes'].append(dict(venue=venue, method=name, unit=kind, reason=reason,
                                             count=len(subset), share=len(subset) / len(frame),
                                             net_bp=subset.net.mean() if kind == 'alerts' else np.nan,
                                             no_possible_bar=(subset.eligible_bars == 0).sum()
                                             if kind == 'events' else None))
    for name, state in contexts.items():
        agreement = state[base.i] * base.s.to_numpy()
        for match, value in [('same', 1), ('opposite', -1), ('inactive', 0)]:
            subset = base[agreement == value]
            tables['alignment'].append(dict(venue=venue, context=name, match=match,
                                            **performance(subset), hits=subset.hit.sum()))
    paired_tests(venue, pairs, tables)
    diagnose(venue, bars, pairs, contexts, tables)


def diagnose(venue, bars, pairs, contexts, tables):
    """Post-hoc audit. These columns never enter the decision stream."""
    scores = pd.read_csv(RESEARCH / 'ref/scores.csv', float_precision='round_trip')
    scores = scores[(scores.k == venue) & scores.test].set_index('i')
    for method, key in [('V18', 'R15'), ('Neutral', 'Neutral')]:
        alerts, matches = pairs[method]
        up, down = scores[key + 'Up'], scores[key + 'Dn']
        over = np.maximum(up, down) >= scores[key + 'Cut']
        direction = np.sign(up - down)
        triggered = cold(scores.index[over & (direction != 0)])
        np.testing.assert_array_equal(triggered, alerts.i)
        np.testing.assert_array_equal(direction.loc[triggered], alerts.s)
        for event in matches.itertuples():
            feasible = possible_bars(event, bars)
            available = feasible[feasible < STOP]
            scored = scores.index.intersection(available)
            crossing = scored[over.loc[scored]]
            correct = crossing[direction.loc[crossing] == event.d]
            if event.hit:
                reason = 'hit'
            elif not len(feasible):
                reason = 'no_price_window'
            elif not len(available):
                reason = 'end_censored'
            elif not len(scored):
                reason = 'missing_inputs'
            elif not len(crossing):
                reason = 'below_cut'
            elif not len(correct):
                reason = 'wrong_or_tied'
            else:
                # Two same-side events cannot share a window under the 12-bar refractory rule.
                assert all(((triggered < j) & (triggered >= j - 6)).any() for j in correct)
                reason = 'cooldown'
            tables['opportunities'].append(dict(
                venue=venue, method=method, e=event.e, side=event.d, price_bars=len(feasible),
                available=len(available), scored=len(scored), above_cut=len(crossing),
                correct_side=len(correct), reason=reason))

    base = pairs['V18'][0]
    for name in ('active15', 'active17'):
        agreement = contexts[name][base.i] * base.s.to_numpy()
        for tag, sign in [('same', 1), ('opposite', -1)]:
            group = base[agreement == sign]
            if group.empty:
                continue
            best_day = group.groupby('day').net.sum().idxmax()
            tables['stability'].append(dict(
                venue=venue, context=name, match=tag, n=len(group), days=group.day.nunique(),
                mean=group.net.mean(), median=group.net.median(),
                without_best_day=group.loc[group.day != best_day, 'net'].mean(),
                first=group.loc[group.day < 305, 'net'].mean(),
                middle=group.loc[group.day.between(305, 334), 'net'].mean(),
                last=group.loc[group.day >= 335, 'net'].mean()))


def review(venue, bars, replay, root, tables):
    for part, group in replay.groupby('part'):
        valid = group.valid
        masks = dict(all_valid=valid, invalid=~valid, pass_dir=group.passDir,
                     rejected=valid & ~group.passDir, low_risk_pass=group.kept,
                     high_risk=valid & group.risk, low_risk=valid & ~group.risk,
                     pullback=group.passDir & (group.move < 0), continuation=group.passDir & (group.move >= 0))
        for tag, mask in masks.items():
            subset = group[mask]
            pnl = outcomes(venue, bars, subset.i.to_numpy() + 1, subset.s.to_numpy(), 5)
            np.testing.assert_array_equal(pnl.right, subset.ok)
            tables['review'].append(dict(venue=venue, period=part, group=tag, **performance(pnl),
                                         stop_rate=subset.hit.mean(), original_net=subset.net.mean()))
    if venue == 'okx':
        frozen = pd.read_csv(root / 'versions/v15/study/V15.csv', encoding='utf-8-sig')
        t = pd.to_datetime(frozen['触发_北京']).dt.tz_localize('Asia/Shanghai').astype('int64') // 1000000
        q = replay.loc[replay.part == 'recent'].set_index('t').loc[t]
        np.testing.assert_array_equal(q.s, np.where(frozen['主方向'] == '多', 1, -1))
        for label, mask in [('agree', frozen['对照分组'] == '同向'), ('disagree', frozen['对照分组'] == '分歧')]:
            r = q[mask.to_numpy()]
            pnl = outcomes(venue, bars, r.i.to_numpy(), r.s.to_numpy(), 6)
            tables['kronos'].append(dict(group=label, **performance(pnl)))


def trend(bars, root, tables):
    study = json.loads((root / 'versions/v16/study/study.json').read_text())
    e = pd.DataFrame(study['events'])
    side = e.s.to_numpy()
    entry_i = (e.open.to_numpy() - T) // BAR_MS
    exit_i = (e.close.to_numpy() - T) // BAR_MS
    entry, finish = bars[entry_i, 1], bars[exit_i, 1]
    np.testing.assert_allclose(net_bp(entry, finish, side, 10, 0), e.net)
    net = net_bp(entry, finish, side, 5, 2)
    fee = settlement('bn', bars, entry_i, e.close.to_numpy(), side, entry)
    assert np.isfinite(fee).all()
    table = e[['t', 's', 'end', 'trigger', 'out', 'entry', 'exitSim', 'gross', 'net', 'full']].copy()
    table['common_net'] = net
    table['funded'] = net + fee
    tables['trend'].append(table)
    for scope, subset in [('all', table), ('long', table[table.s > 0]), ('short', table[table.s < 0]),
                          ('last90', table[table.t > T + START * BAR_MS])]:
        values = subset.funded.sort_values()
        tables['trend_stats'].append(dict(group=scope, n=len(subset), positive=(values > 0).sum(),
                                          common_net=subset.common_net.mean(), funded=values.mean(),
                                          median=values.median(), without_best=values.iloc[:-1].mean(),
                                          without_top3=values.iloc[:-3].mean()))
    moves = pd.DataFrame(study['moves'])
    for name, m in [('all', moves), ('last90', moves[moves.t >= T + (START + D) * BAR_MS])]:
        tables['moves24h'].append(dict(group=name, events=len(m), v15=(m.a > 0).sum(),
                                       v16=(m.b > 0).sum(), only16=((m.a == 0) & (m.b > 0)).sum(),
                                       earlier16=((m.b > 0) & ((m.a == 0) | (m.b < m.a))).sum(),
                                       start15=(m.preA == m.s).sum(), start16=(m.preB == m.s).sum()))
