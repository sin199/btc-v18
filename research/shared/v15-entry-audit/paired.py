"""Post-selection attribution only. Reserve four hours even if an exit happens sooner."""
from pathlib import Path
import sys
import numpy as np
import pandas as pd
from signals import inputs, build, context
from screen import window, csv
from execution import HORIZONS, execute, metrics, price


def main(out):
    raw,bn,tape,funding,settle = inputs(90)
    values = build(raw,context(bn[:raw.i.max()+1],funding))
    paired = []
    for label,lo in [('test',60),('full',0)]:
        ev,(rules,_,risk) = window(raw,values,lo,90)
        allow = rules.flow_volume.to_numpy()
        bench = price(ev,tape,settle,risk,'h4')
        take = execute(bench,allow)
        rows = bench.loc[take,['i','t','entry_t','side','entry','risk']].copy()
        # A four-hour embargo prevents any newly freed capacity from changing the entries.
        assert np.all(np.diff(rows.i)>=48)
        for mode in HORIZONS:
            book = price(ev,tape,settle,risk,mode)
            assert np.array_equal(book.entry,bench.entry) and (book.free<=bench.free).all()
            assert np.array_equal(take,execute(book,take))
            score = metrics(book,take,allow)
            rows[mode] = book.loc[take,'net']/10
            paired.append(dict(period=label,mode=mode,**score))
            print(label,mode,score['n'],round(score['total'],2),round(score['stress'],2),
                  round(score['drawdown'],2),round(score['win_pct'],2))
        csv(rows,out/f'paired-{label}.csv')
    csv(paired,out/'paired.csv')
    limits = []
    for file in ['baseline','verdict','extended']:
        df = pd.read_csv(out/f'{file}.csv')
        for r in df.itertuples():
            if file=='baseline':
                name = r.mode+('_single' if r.single_position else '_raw')
            elif file=='verdict':
                name = r.source+'_'+r.case
            else:
                name = r.period+'_'+r.rule
            avg = r.gross+r.funding
            assert abs(avg-r.fee_slip-r.mean)<1e-7
            limits.append(dict(scenario=name,n=r.n,zero_net_cost_bp=avg,
                               modeled_cost_bp=r.fee_slip,headroom_bp=r.mean))
    csv(limits,out/'costs.csv')


if __name__=='__main__':
    main(Path(sys.argv[1]))
