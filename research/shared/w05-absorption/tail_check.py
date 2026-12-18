"""After results, re-read minute OHLCV inside the best and worst FlowGate paths."""
import argparse
import json
import subprocess
from pathlib import Path
from market import np,pd,F,bars,read_csv,check,old


def load_window(k,t):
    start = t-F
    end = t+12*F
    if k=='bn':
        url = ('https://fapi.binance.com/fapi/v1/klines?symbol=BTCUSDT&interval=1m'
              f'&startTime={start}&endTime={end-1}&limit=65')
    else:
        url = ('https://www.okx.com/api/v5/market/history-candles?instId=BTC-USDT-SWAP'
              f'&bar=1m&after={end}&limit=65')
    reply = json.loads(subprocess.check_output(['curl','-fsSL','--retry','2','--max-time','30',url]))
    if k=='bn':
        assert all(int(r[6])==int(r[0])+59999 for r in reply)
        data = np.array(reply,float)[:,:6]
    else:
        assert reply['code']=='0' and all(r[-1]=='1' for r in reply['data'])
        data = np.array(reply['data'][::-1],float)[:,[0,1,2,3,4,6]]
    np.testing.assert_array_equal(data[:,0],np.arange(start,end,60000))
    return pd.DataFrame(data,columns=['t','open','high','low','close','btc'])


def main(folder,out,replay):
    if out.exists():
        raise FileExistsError(out)
    check()
    samples = read_csv(replay/'minutes.csv') if replay else None
    a = read_csv(folder/'alerts.csv.gz')
    curves,rows = [],[]
    for k in ('bn','okx'):
        b = bars(k)
        calls = a[(a.venue==k)&(a.phase=='main')&(a.method=='FlowGate')]
        for name,ix in [('best',calls.net_bp.idxmax()),('worst',calls.net_bp.idxmin())]:
            r = calls.loc[ix]
            i = int(r.i)
            if replay:
                slab = samples[(samples.venue==k)&(samples.kind==name)]
            else:
                slab = load_window(k,int(r.t)).assign(venue=k,kind=name)
            curves.append(slab)
            np.testing.assert_array_equal(slab.t,np.arange(r.t-F,r.t+12*F,60000))
            x = slab.iloc[:,:6].values.reshape(13,5,6)
            aggregated = np.column_stack([x[:,0,0],x[:,0,1],x[:,:,2].max(1),x[:,:,3].min(1),
                                          x[:,-1,4],x[:,:,5].sum(1)])
            np.testing.assert_allclose(aggregated,b[i:i+13,:6],atol=1e-6,rtol=1e-7)
            net = old.net(x[2,0,1],x[-1,-1,4],r.s)
            np.testing.assert_allclose(net,r.net_bp,atol=1e-8)
            # Exclude every call whose simulated holding interval overlaps this path.
            other = calls[(calls.i+12<i+2)|(calls.i+2>i+12)]
            rows.append(dict(venue=k,kind=name,i=i,issued_utc=pd.Timestamp(int(r.t),unit='ms',tz='UTC'),
                  side=r.s,entry=x[2,0,1],finish=x[-1,-1,4],net_bp=net,hit=r.hit,early=r.early,
                  overlaps=len(calls)-len(other),others_bp=other.net_bp.mean()))
    out.mkdir(parents=True)
    pd.concat(curves).to_csv(out/'minutes.csv',index=False,float_format='%.17g')
    pd.DataFrame(rows).to_csv(out/'extremes.csv',index=False,float_format='%.17g')


if __name__=='__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('folder',type=Path)
    p.add_argument('--output',type=Path,required=True)
    p.add_argument('--replay',type=Path,help='Use existing public minute snapshots offline')
    args = p.parse_args()
    main(args.folder,args.output,args.replay)
