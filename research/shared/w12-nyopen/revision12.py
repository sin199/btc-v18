"""Supplement only. Cross-check two public Binance endpoints on all zero-volume days."""
import argparse
import gzip
import hashlib
import json
import time
from clock12 import HERE,DAY,F,D,Path,np,pd,stamp,tape,subprocess,read


def checkday(dest,t,minutes,fetch,expected):
    n = 1440//minutes
    url = ('https://fapi.binance.com/fapi/v1/klines?symbol=BTCUSDT'
           f'&interval={minutes}m&startTime={t}&endTime={t+DAY-1}&limit={n}')
    file = dest/f'{t}-{minutes}m.json.gz'
    if fetch:
        raw = subprocess.check_output(['curl','-fsSL','--max-time','35','--retry','3',url])
        time.sleep(.3)
        with gzip.GzipFile(str(file),'xb',mtime=0) as f:
            f.write(raw)
    else:
        raw = gzip.decompress(file.read_bytes())
    sha = hashlib.sha256(raw).hexdigest()
    if not fetch:
        assert expected[url]==sha
    x = np.asarray(json.loads(raw),float)
    assert x.shape==(n,12) and np.isfinite(x).all()
    np.testing.assert_array_equal(x[:,0],t+np.arange(n)*minutes*60000)
    np.testing.assert_array_equal(x[:,6],x[:,0]+minutes*60000-1)
    assert ((x[:,5]==0)==(x[:,8]==0)).all() and (x[:,5]>=0).all()
    y = x.reshape(D,-1,12)
    out = np.c_[y[:,0,0],y[:,0,1],y[:,:,2].max(1),y[:,:,3].min(1),y[:,-1,4],
                y[:,:,5].sum(1),y[:,:,8].sum(1)]
    return out,dict(url=url,sha256=sha,rows=n,file=file.name)


def reconcile(b,folder,fetch=False):
    assert __debug__
    z = b[(b[:,0]>=stamp('2022-01-01'))&(b[:,5]==0),0].astype('int64')
    expected = {}
    if fetch:
        folder.mkdir(parents=True)
    else:
        expected = read(folder/'sources.csv').set_index('url').sha256.to_dict()
    sources,details,daily = [],[],[]
    updated = b.copy()
    for t in (np.unique(z//DAY)*DAY).tolist():
        start = int((t-b[0,0])//F)
        old = b[start:start+D]
        five,src5 = checkday(folder,t,5,fetch,expected)
        one,src1 = checkday(folder,t,1,fetch,expected)
        sources.extend([src5,src1])
        np.testing.assert_array_equal(old[:,0],one[:,0])
        agree = np.isclose(five,one,rtol=0,atol=1e-6).all(1)
        diff = ~np.isclose(old,five[:,:6],rtol=0,atol=1e-6).all(1)
        idx = np.flatnonzero(agree&diff)
        updated[start+idx] = five[idx,:6]
        for i in np.flatnonzero(diff|~agree|(old[:,5]==0)):
            row = dict(t=int(old[i,0]),changed=bool(agree[i] and diff[i]),agree=bool(agree[i]))
            for key,tab in [('old',old),('m5',five),('m1',one)]:
                for name,v in zip(['o','h','l','c','v','trades'],tab[i,1:]):
                    row[key+'_'+name] = v
            details.append(row)
        daily.append(dict(utc_day=pd.Timestamp(t,unit='ms').strftime('%Y-%m-%d'),
                          zeros=int((old[:,5]==0).sum()),api_zeros=int((five[:,5]==0).sum()),
                          disagree=int((~agree).sum()),changed=len(idx)))
    for name,rows in [('sources',sources),('days',daily),('changes',details)]:
        path = folder/(name+'.csv')
        if fetch:
            pd.DataFrame(rows).to_csv(path,index=False)
        else:
            assert pd.DataFrame(rows).to_csv(index=False).encode()==path.read_bytes()
    return updated


if __name__=='__main__':
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--fetch',type=Path,help='new directory for optional fresh downloads')
    dest = ap.parse_args().fetch
    folder = dest or HERE/'revisions'
    reconcile(tape('bn'),folder,dest is not None)
    print((folder/'days.csv').read_text())
