"""Isolate expiry sensitivity on the exact V15 and V17.1 opportunities used by V21."""
from argparse import ArgumentParser
from pathlib import Path

from market21 import HERE, LEGACY, market, net_bp, np, pd, read, signals
from rules21 import simulate

HORIZON = {'V15': 6, 'V17.1': 5}


def compare(folder):
    book = read(folder/'trades.csv.gz')
    book = book[book.source.isin(HORIZON)].copy()
    archived = read(LEGACY/'results/alerts.csv.gz').query("method=='V15'")
    result = []
    for venue, calls in signals().groupby('venue'):
        bars, ticks, tape, coverage = market(venue, calls)
        assert coverage.minute_ok.all()
        ticks = ticks.tolist()
        original = archived[archived.venue==venue].set_index('i')
        group = book[book.venue==venue].copy()
        group['end'] = group.i + group.source.map(HORIZON)
        # The last bar closes before the following open, even if timestamps coincide.
        touch = group.filled & (group.exit_i <= group.end)
        price = np.where(touch, group.exit_price, bars[group.end,4])
        group['short_bp'] = net_bp(group.entry, price, group.side, 5, 2)
        assert group.filled.equals(group.short_bp.notna())
        direct = group.query("entry_rule=='Direct' and exit_rule=='Hold'")
        for source, part in direct.groupby('source'):
            parent = original.loc[part.end-6]
            np.testing.assert_array_equal(parent.s, part.side)
            np.testing.assert_allclose(parent.finish30, bars[part.end,4], atol=1e-7, rtol=0)
            if source=='V15':
                np.testing.assert_allclose(parent.net30, part.short_bp, atol=1e-7, rtol=0)
        for r, expected, early in zip(group.itertuples(), price, touch):
            if not r.filled:
                continue
            trade, updates = simulate(ticks, tape, r.i, int(r.start), r.side,
                                      round(r.distance*10), r.exit_rule, horizon=HORIZON[r.source])
            assert trade['exit_price']==round(expected*10)
            assert all(m[0]<=r.end for m in updates)
            if early:
                assert (trade['exit_i'],trade['offset'],trade['reason'])==(r.exit_i,r.offset,r.reason)
            else:
                assert trade['reason']=='expiry' and trade['exit_i']==r.end
        for (source,entry,rule), part in group.groupby(['source','entry_rule','exit_rule']):
            values = part.short_bp.dropna()
            n = len(values)
            assert n>0
            result.append(dict(venue=venue, source=source, minutes=HORIZON[source]*5,
                entry_rule=entry, exit_rule=rule, signals=len(part), trades=n,
                trade_bp=values.mean(), signal_bp=part.short_bp.fillna(0).mean(),
                tail5_bp=values.nsmallest((n+19)//20).mean(), win_rate=(values>0).mean(),
                vs_60_bp=values.mean()-part.net_bp.mean()))
    assert len(result)==84 and len(book)==3275*21
    return pd.DataFrame(result)


if __name__=='__main__':
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('--results', type=Path, default=HERE/'results')
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    table = compare(args.results)
    table.to_csv(args.output, index=False, mode='x', float_format='%.12g')
    print('Checked', len(table), 'groups at their original expiries')
