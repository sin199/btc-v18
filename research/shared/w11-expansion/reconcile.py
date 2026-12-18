"""Compare monthly downloads to five-minute API snapshots and resolve via minutes."""
import json
import time
import hashlib
from concurrent.futures import ThreadPoolExecutor
import numpy as np
import pandas as pd


def reconcile(cache,x,sources,get,source,start,stop,step,day,names):
    def batch(first,n,width):
        interval = width//60000
        url = ('https://fapi.binance.com/fapi/v1/klines?symbol=BTCUSDT'
               f'&interval={interval}m&startTime={first}&endTime={first+n*width-1}&limit={n}')
        time.sleep(.25)
        path = get(cache,f'bn-{first}-{n}-{width}.raw',url)
        raw = np.asarray(json.loads(path.read_bytes()),float)
        np.testing.assert_array_equal(raw[:,0],np.arange(first,first+n*width,width))
        np.testing.assert_array_equal(raw[:,6],raw[:,0]+width-1)
        assert ((raw[:,5]==0)==(raw[:,8]==0)).all()
        return raw[:,[0,1,2,3,4,5,7]],source(url,path,raw,'bn_'+str(interval)+'m')
    with ThreadPoolExecutor(3) as pool:
        pages = [pool.submit(batch,j,min(1000,(stop-j)//step),step) for j in range(start,stop,1000*step)]
        blocks,meta = zip(*(f.result() for f in pages))
        sources.extend(meta)
    api = np.vstack(blocks)
    raw = x[(x[:,0]>=start)&(x[:,0]<stop)].copy()
    np.testing.assert_array_equal(raw[:,0],api[:,0])
    def equal(a,b):
        return np.isclose(a,b,atol=1e-6,rtol=1e-10).all(axis=-1)
    issues = ~equal(raw,api)|(raw[:,5]==0)|(api[:,5]==0)
    print('discrepancies or zeros',issues.sum(),flush=True)
    logs = []
    for n in np.unique(np.flatnonzero(issues)//288):
        t = start+int(n)*day
        minutes,entry = batch(t,1440,60000)
        sources.append(entry)
        one = minutes.reshape(288,5,7)
        agg = np.column_stack([one[:,0,0],one[:,0,1],one[:,:,2].max(1),one[:,:,3].min(1),
                               one[:,-1,4],one[:,:,5].sum(1),one[:,:,6].sum(1)])
        for j in np.flatnonzero(issues[n*288:(n+1)*288]):
            i = n*288+j
            a,b,c = raw[i],api[i],agg[j]
            assert equal(c,b) or equal(c,a),(t,i,a,b,c)
            which = 'api' if equal(c,b) else 'archive'
            if a[5]==b[5]==0:
                assert c[5]==0 and (one[j,:,5]==0).all()
                which = 'closed_zero'
            row = dict(t=int(a[0]),chosen=which)
            for key,vals in [('archive',a),('api',b),('minute',c)]:
                row.update({key+'_'+col:v for col,v in zip(names[1:],vals[1:])})
            logs.append(row)
            if which=='api':
                raw[i] = b
    return raw,pd.DataFrame(logs)
