"""Package an offline comparison of the audited V21 trades and five-minute bars."""
from argparse import ArgumentParser
from collections import defaultdict
from contextlib import chdir
import json
from math import isnan
from pathlib import Path

from market21 import HERE, ROOT, load, np, read
from rules21 import ENTRIES, EXITS


def tick(value):
    return None if isnan(value) else round(value*10)


def pack(folder):
    """Prices in 0.1 USDT. All times in minutes from the signal close, except signal_ms."""
    moves = defaultdict(list)
    for r in read(folder/'moves.csv.gz').itertuples():
        moves[r.venue,r.source,r.i,r.entry_rule,r.exit_rule].append(
            [(r.active_i-r.i-1)*5, tick(r.extreme), tick(r.stop), r.reason])
    with chdir(ROOT):
        prices = {v: np.rint(load(v)[:,1:5]*10).astype(int) for v in ('bn','okx')}
    groups = defaultdict(dict)
    total = filled = 0
    for r in read(folder/'trades.csv.gz').itertuples():
        group = groups['/'.join((r.source, r.venue, r.period))]
        if r.i not in group:
            candles = prices[r.venue][r.i+1:r.i+13].tolist()
            assert len(candles) == 12
            group[r.i] = [r.i, r.signal_ms, r.side, tick(r.close), tick(r.distance), candles, {}]
        entries = group[r.i][-1]
        if r.entry_rule not in entries:
            entries[r.entry_rule] = [tick(r.trigger)]
            if r.filled:
                entries[r.entry_rule].extend([(int(r.start)-r.i-1)*5, tick(r.entry), tick(r.be), {}])
        entry = entries[r.entry_rule]
        assert (len(entry) > 1) == r.filled
        total += 1
        if r.filled:
            filled += 1
            updates = moves.pop((r.venue,r.source,r.i,r.entry_rule,r.exit_rule), [])
            assert r.exit_rule not in entry[-1]
            entry[-1][r.exit_rule] = [
                tick(r.initial), tick(r.target), tick(r.exit_price), (int(r.exit_ms)-r.signal_ms)//60000,
                int(r.width), round(r.net_bp, 5), r.reason, int(r.gap), int(r.double), updates]
    assert not moves and (total, filled)==(119406,59374)
    for group in groups.values():
        for row in group.values():
            assert set(row[-1]) == set(ENTRIES)
            for entry in row[-1].values():
                if len(entry)>1:
                    assert set(entry[-1]) == set(EXITS)
    return {key: [group[i] for i in sorted(group)] for key, group in sorted(groups.items())}


if __name__ == '__main__':
    cli = ArgumentParser(description=__doc__)
    cli.add_argument('--results', type=Path, default=HERE/'results')
    cli.add_argument('--output', type=Path, required=True)
    args = cli.parse_args()
    data = json.dumps(pack(args.results), separators=(',', ':'), allow_nan=False)
    assert '<' not in data
    template = (HERE/'review.tpl.html').read_text()
    assert template.count('/*LEDGER*/')==1
    with args.output.open('x') as f:
        f.write(template.replace('/*LEDGER*/',data))
