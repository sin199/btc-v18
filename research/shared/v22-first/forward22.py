"""Offline replay for a single precommitted future calendar window. No orders or scheduled jobs."""
import gzip
import json
from hashlib import sha256
from pathlib import Path
import subprocess
import sys
import time
from tape import HERE,ROOT,np,pd,read,M,F,D,N,T,tape
from source22 import features,AUDIT
from first import first
from study import score

BASE = T+N*F
BEGIN = BASE+3*D*F
STOP = BEGIN+27*D*F
LAST = STOP+16*M


def fetch(url):
    return json.loads(subprocess.check_output(['curl','-fsS','--retry','3','--max-time','30',url]))


def page(k,kind,step,end,count):
    bar = '1m' if step==M else '5m'
    if k=='bn':
        path = dict(swap='klines?symbol',idx='indexPriceKlines?pair',mark='markPriceKlines?symbol')
        url = f'https://fapi.binance.com/fapi/v1/{path[kind]}=BTCUSDT&interval={bar}&endTime={end-1}&limit={count}'
        rows = fetch(url)
    else:
        path = dict(swap='candles?instId=BTC-USDT-SWAP',idx='index-candles?instId=BTC-USDT',
                    mark='mark-price-candles?instId=BTC-USDT-SWAP')
        url = f'https://www.okx.com/api/v5/market/history-{path[kind]}&bar={bar}&after={end}&limit={count}'
        z = fetch(url)
        assert z['code']=='0' and all(r[-1]=='1' for r in z['data'])
        rows = z['data'][::-1]
    np.testing.assert_array_equal([int(r[0]) for r in rows],np.arange(end-step*count,end,step))
    if kind!='swap':
        return np.array([r[4] for r in rows],float)
    cols = [0,1,2,3,4] if step==M else [0,1,2,3,4,5 if k=='bn' else 6,7]
    return np.array([[r[j] for j in cols] for r in rows],float)


def series(k,kind,step,start,stop):
    pieces = []
    while stop>start:
        n = min(300 if k=='okx' else 1000,(stop-start)//step)
        pieces.append(page(k,kind,step,stop,n))
        stop -= n*step
        time.sleep(.17)
    return np.concatenate(pieces[::-1])


def collect(target):
    if time.time()*1000<LAST+60000:
        raise RuntimeError('Final input period not complete. No partial results.')
    snapshots = {}
    for k in ('bn','okx'):
        parts = [series(k,a,F,BASE-D*F,STOP) for a in ['swap','idx','mark']]
        snapshots[k] = np.column_stack(parts)
        snapshots[k+'_minute'] = series(k,'swap',M,BEGIN,LAST)
    target.mkdir(parents=True)
    p = target/'public.npz'
    np.savez_compressed(p,**snapshots)
    (target/'INPUT.sha256').write_text(sha256(p.read_bytes()).hexdigest()+'  public.npz\n')


def predict(k,b):
    model = json.loads((ROOT.parent/f'web/{k}.json').read_text())
    assert model['start']==BASE and model['expires']==STOP
    np.testing.assert_array_equal(b[:,0],np.arange(len(b))*F+BASE-D*F)
    assert np.isfinite(b).all() and (b>0).all() and b[-1,0]+F<=STOP
    _,signed = features(b)
    def trends(n):
        c,a,z = model['ema'][str(n)]
        values = []
        for t,_,_,_,price,*_ in b[D:]:
            if (t+F)%(n*F)==0:
                c = price
                a += (c-a)*2/21
                z += (c-z)*2/51
            values.append(int(c>a>z)-int(c<a<z))
        return values
    x = np.column_stack([signed[D:],trends(12),trends(48)])
    bank = model['price']
    return np.sign(np.clip(x/bank['rms'],-5,5)@bank['w']).astype(int)


def interval(pred,y):
    valid = (abs(y)==1)&(pred!=0)
    correct = valid&(pred==y)
    def sums(a):
        return a.reshape(27,D).sum(1)[days].sum(1)
    p = np.random.default_rng(2202).integers(27,size=(10000,4))
    days = ((p[:,:,None]+np.arange(7))%27).reshape(-1,28)[:,:27]
    n = sums(valid)
    assert n.min()>0
    return np.quantile(sums(correct)/n,[.0125,.9875])


def final(src,dest):
    if time.time()*1000<LAST+60000:
        raise RuntimeError('Calendar window still incomplete')
    subprocess.run(['sha256sum','--quiet','-c','INPUT.sha256'],cwd=src,check=True)
    subprocess.run(['sha256sum','--quiet','-c','INPUTS.sha256'],cwd=HERE,check=True)
    subprocess.run(['sha256sum','--quiet','-c','INPUTS.sha256'],cwd=HERE.parent/'v22-exits',check=True)
    dest.mkdir(parents=True)
    data = np.load(src/'public.npz')
    results = []
    for k in ('bn','okx'):
        b,m = data[k],data[k+'_minute']
        np.testing.assert_array_equal(b[:,0],np.arange(BASE-D*F,STOP,F))
        np.testing.assert_array_equal(m[:,0],np.arange(BEGIN,LAST,M))
        assert np.isfinite(m).all() and (m>0).all()
        o,h,l,c = m[:,1:5].T
        assert (h>=np.maximum(o,c)).all() and (l<=np.minimum(o,c)).all()
        bars = m[:-16,1:].reshape(-1,5,4)
        check = np.column_stack([bars[:,0,0],bars[:,:,1].max(1),bars[:,:,2].min(1),bars[:,-1,3]])
        np.testing.assert_array_equal(check,b[-27*D:,1:5])
        pred = -predict(k,b)[-27*D:]
        out = first(m[:,1:],20,15,1,len(pred))
        y,minutes,_,_,base = out
        lo,hi = interval(pred,y)
        cases = []
        for phase in [-1,0,1,2,3]:
            valid = (np.arange(len(pred))%4==phase)|(phase==-1)
            for side in [0,1,-1]:
                cases.append(dict(venue=k,phase=phase,**score(pred,valid,out,side)))
        passed = lo>.5 and all(r['accuracy']>.5 for r in cases[:3]) and all(
            r['accuracy']>=.5 for r in cases[3:] if not r['side'])
        cases[0].update(lo=lo,hi=hi,passed=passed)
        results.extend(cases)
        pd.DataFrame(dict(signal_ms=np.arange(BEGIN+F,STOP+F,F),side=pred,base=base,
                          truth=y,minute=minutes)).to_csv(dest/(k+'.csv'),index=False)
    pd.DataFrame(results).to_csv(dest/'summary.csv',index=False)


def test(online=False):
    assert pd.Timestamp(BEGIN,unit='ms')==pd.Timestamp('2026-12-19')
    assert pd.Timestamp(LAST,unit='ms')==pd.Timestamp('2027-01-15 00:16')
    for k in ['bn','okx']:
        def load(kind):
            with gzip.open(AUDIT/f'inputs/{k}-{kind}.json.gz') as f:
                return np.array(json.load(f))
        b = np.column_stack([load('swap'),load('idx')[:,4],load('mark')[:,4]])
        pred = predict(k,b)
        ref = read(AUDIT/'results/gates.csv').query('venue==@k')
        np.testing.assert_array_equal(pred,ref.direction)
        np.testing.assert_array_equal(predict(k,b[:-5]),pred[:-5])
        lo,hi = interval(np.ones(27*D),np.ones(27*D))
        assert lo==hi==1
        if online:
            _,m,_,_,_ = tape(k)
            bar = BASE+100*F
            actual = np.column_stack([page(k,a,F,bar,32) for a in ['swap','idx','mark']])
            np.testing.assert_allclose(actual,b[D+68:D+100],rtol=0,atol=1e-6)
            minute = page(k,'swap',M,bar,32)
            np.testing.assert_array_equal(minute[:,1:],m[N*5+468:N*5+500])
        print(k,'published D1 predictions verified',len(pred),flush=True)


if __name__=='__main__':
    assert __debug__
    action,*args = sys.argv[1:]
    if action in ('test','smoke'):
        test(action=='smoke')
    elif action=='collect':
        collect(Path(args[0]))
    elif action=='score':
        final(*map(Path,args))
    else:
        raise ValueError(action)
