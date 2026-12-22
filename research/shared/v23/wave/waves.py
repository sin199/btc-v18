"""Generate the price-only clock before consulting any strategy. All times UTC."""
from clocks_wave import (START, STEP, D, H, MINUTE, np, pd, POLICIES)
from label import classify

REASONS = ['impossible', 'warmup', 'no_raw', 'blocked', 'late', 'repriced', 'wrong', 'hit']
OTHERS = ['a1', 'hour', 'long', 'short']


def windows(b, ticks, valid, x):
    j = np.arange(START, len(b)-H)
    j = j[valid[j]]
    # Reference opportunities have no delay or alert gate.
    parts = []
    for rows in np.array_split(j, 6):
        _, first, touch, close, end = classify(ticks, rows, 0, 0)
        ok = (touch != 0) & (touch == close)
        ids = rows[ok]
        one = classify(ticks, ids, 1, 11)[0]
        two = classify(ticks, ids, 2, 12)[0]
        stamp = b.t.values[ids]
        parts.append(pd.DataFrame(dict(j=ids, t=stamp, side=touch[ok],
                    touch=stamp+first[ok]*MINUTE, confirm=stamp+end[ok]*STEP,
                    ready=np.isfinite(x.values[ids]).all(1), second15=one, second89=two)))
    return pd.concat(parts, ignore_index=True)


def cluster(w, width):
    """Same direction, measured from first touch in the group, no chaining."""
    side, t = w.side.values, w.touch.values
    ix = np.lexsort((t, side))
    start = np.zeros(len(ix), np.int64)
    stop, sign = -1, 0
    for pos in ix:
        if t[pos] > stop or side[pos] != sign:
            sign, head = side[pos], t[pos]
            stop = head+width*MINUTE
        start[pos] = head
    return start


def annotate(w, raw, width):
    start = cluster(w, width)
    ids, inv = np.unique(start*w.side.values, return_inverse=True)
    count = len(ids)
    side = w.side.to_numpy()
    def n(mask):
        return np.bincount(inv[mask], minlength=count)
    def any_in(mask):
        return n(mask) > 0
    r = raw.set_index('j').reindex(w.j)
    ready = w.ready.values
    has = r.t.notna().to_numpy()
    assert not (has & ~ready).any()
    np.testing.assert_array_equal(r.t.values[has], w.t.values[has])
    out = pd.DataFrame(dict(wave=ids, onset=np.abs(ids), side=np.sign(ids),
                            anchors=np.bincount(inv), raw=n(has)))
    sample = w.assign(wave=ids[inv])
    for rule in POLICIES:
        chosen = r[rule].eq('sent').values
        out[rule+'_issued'] = n(chosen)
        times = raw.loc[raw[rule] == 'sent', 't'].to_numpy()
        out[rule+'_near'] = (np.searchsorted(times, out.onset, side='right') >
                             np.searchsorted(times, out.onset-60*MINUTE, side='left'))
    for delay, gap in ((15, 11), (89, 12)):
        early = w.t.values+gap*MINUTE <= start
        valid = early & (w['second'+str(delay)].values == side)
        sample[f'valid{delay}'] = valid
        possible = any_in(valid)
        usable = any_in(valid & ready)
        out[f'possible{delay}'], out[f'usable{delay}'] = possible, usable
        out[f'raw_ok{delay}'] = any_in(valid & has)
        for rule in POLICIES:
            sent = r[rule].eq('sent').values
            aligned = valid & sent
            correct = aligned & (side == r.dual.values)
            hit = any_in(correct)
            codes = np.select([~possible, ~usable, ~any_in(has), ~any_in(sent),
                               ~any_in(sent & early), ~any_in(aligned), ~hit],
                              REASONS[:-1], default='hit')
            out[f'{rule}{delay}'] = codes
            assert np.array_equal(codes == 'hit', hit)
            if delay == 15:
                lead = np.zeros(count, int)
                np.maximum.at(lead, inv[correct], (start[correct]-w.t.values[correct])//MINUTE)
                out[rule+'_lead'] = np.where(hit, lead-.25, np.nan)
                out[rule+'_post'] = any_in(sent) & ~any_in(sent & (w.t.values < start))
            if rule == 'old':
                for name in OTHERS:
                    if name in ('long', 'short'):
                        same = side == (1 if name == 'long' else -1)
                    else:
                        same = side == r[name].values
                    out[f'{name}{delay}'] = any_in(aligned & same)
    return out.sort_values(['onset', 'side']).reset_index(drop=True), sample


def coverage(g, width):
    for delay in [15, 89]:
        for rule in POLICIES:
            col = g[f'{rule}{delay}']
            for s in [0, 1, -1]:
                take = g.side.eq(s) if s else g.side.ne(0)
                active = take & g[f'usable{delay}']
                counter = {k: int(sum(take & col.eq(k))) for k in REASONS}
                assert sum(counter.values()) == sum(take)
                quiet = active & ~g[f'{rule}_near']
                no_raw = take & col.eq('no_raw')
                late = take & col.eq('late')
                yield dict(width=width, delay=delay, rule=rule, side=s, waves=sum(take),
                           possible=sum(take & g[f'possible{delay}']), usable=sum(active),
                           **counter, missed=sum(active)-counter['hit'],
                           raw_usable=sum(active & g[f'raw_ok{delay}']),
                           no_raw_quiet=sum(no_raw & quiet), no_raw_other=sum(no_raw & ~quiet),
                           blocked_usable=sum(active & col.eq('blocked') & g[f'raw_ok{delay}']),
                           late_usable=sum(late & g[f'raw_ok{delay}']),
                           post=sum(late & g[rule+'_post']) if delay == 15 else None)


def compare(g, k, y, first_ms):
    active = g.usable15
    new, old = g.pace15.eq('hit'), g.old15.eq('hit')
    count = 13 if y == 2026 else 52
    weekly = np.zeros((count, 3))
    week = (g.onset-first_ms)//(7*D*STEP)
    assert week.min() >= 0 and week.max() < count
    np.add.at(weekly, week, np.column_stack([active, new, old]))
    idx = np.random.default_rng(2309).integers(count, size=(10000, count))
    n, a, b = weekly[idx].sum(1).T
    good = n > 0
    tail = .00625 if k == 'okx' and y < 2026 else .025
    lo, hi = np.quantile((a-b)[good]/n[good], [tail, 1-tail])
    return dict(waves=len(g), usable=sum(active), old=sum(old), pace=sum(new),
             gained=sum(new & ~old), lost=sum(old & ~new),
             up_change=sum(new & g.side.eq(1))-sum(old & g.side.eq(1)),
             down_change=sum(new & g.side.eq(-1))-sum(old & g.side.eq(-1)),
             change89=sum(g.pace89 == 'hit')-sum(g.old89 == 'hit'),
             delta=(sum(new)-sum(old))/sum(active), level=1-2*tail, low=lo, high=hi, discarded=sum(~good))
