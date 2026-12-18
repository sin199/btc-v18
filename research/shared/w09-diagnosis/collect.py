"""Standalone, optional refresh of the last two closed UTC days from public APIs."""
import argparse
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'w06-regimes'))
from feeds import get, clocks, BN, OK, PAIR, F, np, pd, write

START = 1797379200000
END = START+576*F


def block(k,start,end):
    cols = []
    for kind in ('contract','index','mark'):
        if k=='bn':
            path = {'contract':'klines?symbol','index':'indexPriceKlines?pair',
                    'mark':'markPriceKlines?symbol'}[kind]
            rows = get(BN+path+f'=BTCUSDT&interval=5m&startTime={start}&endTime={end-1}&limit=576')
            assert all(int(r[6])==int(r[0])+F-1 for r in rows)
        else:
            path = {'contract':'candles','index':'index-candles','mark':'mark-price-candles'}[kind]
            inst = 'BTC-USDT' if kind=='index' else PAIR
            rows = get(OK+f'market/history-{path}?instId={inst}&bar=5m&after={end}&limit=96')[::-1]
            assert all(r[-1]=='1' for r in rows)
        a = np.asarray(rows,float)
        np.testing.assert_array_equal(a[:,0],np.arange(start,end,F))
        assert (a[:,3]>0).all() and (a[:,3]<=a[:,[1,4]].min(1)).all() and (a[:,2]>=a[:,[1,4]].max(1)).all()
        if kind=='contract':
            cols.extend(a[:,[0,1,2,3,4,5 if k=='bn' else 6,7]].T)
        else:
            cols.append(a[:,4])
    return pd.DataFrame(dict(zip('t o h l c v q index mark'.split(),cols,strict=True))).assign(venue=k)


if __name__=='__main__':
    p = argparse.ArgumentParser()
    p.add_argument('--output',required=True,type=Path)
    args = p.parse_args()
    assert __debug__ and min(clocks().values())>END
    bn = block('bn',START,END)
    ox = [block('okx',start,start+96*F) for start in range(START,END,96*F)]
    write(pd.concat([bn,*ox]),args.output)
