"""Optional re-fetch of the six closed hours after W09, using public feeds only."""
import argparse
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent/'w06-regimes'))
from feeds import BN,OK,PAIR,F,get,clocks,np,pd,write,candles

START = 1797552000000
END = START+72*F


def sample(k):
    base = candles(k,START,END)
    for kind in ('contract','index','mark'):
        if k=='bn':
            path = dict(contract='klines?symbol',index='indexPriceKlines?pair',mark='markPriceKlines?symbol')[kind]
            raw = get(BN+path+f'=BTCUSDT&interval=5m&startTime={START}&endTime={END-1}&limit=72')
            assert all(int(r[6])==int(r[0])+F-1 for r in raw)
        else:
            name = dict(contract='candles',index='index-candles',mark='mark-price-candles')[kind]
            inst = 'BTC-USDT' if kind=='index' else PAIR
            raw = get(OK+f'market/history-{name}?instId={inst}&bar=5m&after={END}&limit=72')[::-1]
            assert all(r[-1]=='1' for r in raw)
        data = np.asarray(raw,float)
        np.testing.assert_array_equal(data[:,0],base.t)
        assert (data[:,3]>0).all() and (data[:,3]<=data[:,[1,4]].min(1)).all()
        assert (data[:,2]>=data[:,[1,4]].max(1)).all()
        if kind=='contract':
            np.testing.assert_array_equal(data[:,4],base.c)
            base['q'] = data[:,7]
        else:
            base[kind] = data[:,4]
    return base


if __name__=='__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',type=Path,required=True)
    args = parser.parse_args()
    assert __debug__ and min(clocks().values())>END
    write(pd.concat([sample(k) for k in ['bn','okx']]),args.output)
