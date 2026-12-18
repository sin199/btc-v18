"""One prospective research snapshot, including abstentions. Public endpoints only."""
import argparse
import json
import time
from pathlib import Path
from signals import W03,inputs_check,np,pd,old,D,N,F,T,bars,issue
from importlib.util import spec_from_file_location,module_from_spec
spec = spec_from_file_location('w03_collect',W03/'collect.py')
api = module_from_spec(spec)
spec.loader.exec_module(api)
get,BN,OK,PAIR = api.get,api.BN,api.OK,api.PAIR

START = T+367*D*F


def fetch(folder):
    folder.mkdir(parents=True,exist_ok=False)
    t1 = int(get(BN+'time')['serverTime'])
    t2 = int(get(OK+'public/time')[0]['ts'])
    assert abs(t2-t1)<60000
    cutoff = min(t1,t2)//F*F
    count = (cutoff-START)//F
    assert 1<=count<=288
    a = get(BN+f'klines?symbol=BTCUSDT&interval=5m&startTime={START}&endTime={cutoff-1}&limit={count}')
    z = get(OK+f'market/history-candles?instId={PAIR}&bar=5m&after={cutoff}&limit={count}')[::-1]
    assert all(row[-1]=='1' for row in z)
    assert all(int(r[6])==int(r[0])+F-1 for r in a)
    parts = []
    for k,rows,idx in [('bn',a,5),('okx',z,6)]:
        part = pd.DataFrame(np.array(rows,float)[:,[0,1,2,3,4,idx]],
                            columns=['t','o','h','l','c','v']).assign(venue=k)
        np.testing.assert_array_equal(part.t,np.arange(START,cutoff,F))
        assert (part.h>=part[['o','c']].max(axis=1)).all() and (part.l<=part[['o','c']].min(axis=1)).all()
        assert (part.l>0).all() and (part.v>0).all()
        parts.append(part)
    pd.concat(parts,ignore_index=True).to_csv(folder/'bars.csv',index=False,float_format='%.17g')
    now = int(time.time()*1000)
    assert cutoff<=now<cutoff+F
    meta = dict(binance_ms=t1,okx_ms=t2,captured_ms=now,cutoff_ms=cutoff,expires_ms=cutoff+12*F)
    (folder/'clock.json').write_text(json.dumps(meta,indent=2)+'\n')


def snapshot(folder,out):
    if out.exists():
        raise FileExistsError(out)
    meta = json.loads((folder/'clock.json').read_text())
    bars_today = pd.read_csv(folder/'bars.csv',float_precision='round_trip')
    bank = pd.read_csv(W03/'results/paths.csv.gz')
    results = []
    for k in ['bn','okx']:
        a = bars_today[bars_today.venue==k].iloc[:,:6].to_numpy()
        b = np.vstack([bars(k),a])
        np.testing.assert_array_equal(b[:,0],np.arange(T,meta['cutoff_ms'],F))
        ref = bank[(bank.k==k)&(bank.seg==365)]
        ix = np.arange(ref.i.max(),len(b))
        v = np.rint(old.new_neutral(k,b,ix)*2048).astype(int)
        np.testing.assert_array_equal(v[0],ref[['up','down']].iloc[-1])
        more = pd.DataFrame(dict(k=k,seg=365,i=ix[1:],up=v[1:,0],down=v[1:,1]))
        allref = pd.concat([ref,more],ignore_index=True)
        test,_,_ = issue(k,b,allref,'extra')
        row = test.tail(1).assign(venue=k,cutoff_ms=meta['cutoff_ms'],expires_ms=meta['expires_ms'])
        assert row.i.iat[0]==len(b)-1
        results.append(row)
    pd.concat(results).to_csv(out,index=False,float_format='%.17g')


if __name__=='__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('folder',type=Path)
    parser.add_argument('--capture',action='store_true')
    parser.add_argument('--output',type=Path,required=True)
    args = parser.parse_args()
    inputs_check()
    if args.capture:
        fetch(args.folder)
    snapshot(args.folder,args.output)
    if args.capture:
        meta = json.loads((args.folder/'clock.json').read_text())
        finished = int(time.time()*1000)
        assert finished<meta['expires_ms']
        meta['finished_ms'] = finished
        (args.folder/'clock.json').write_text(json.dumps(meta,indent=2)+'\n')
    print('Saved predictions without reading future outcomes')
