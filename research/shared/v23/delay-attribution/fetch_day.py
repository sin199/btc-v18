"""Archive official JSON responses for the additional settled UTC day."""
from concurrent.futures import ThreadPoolExecutor
import gzip
from hashlib import sha256
import json
from pathlib import Path
import sys

EXT = Path(__file__).resolve().parent.parent/'receipt-extension'
sys.path.insert(0,str(EXT))
import collect_exchange as source

BEGIN = 1797897600000
END = BEGIN+86400000
MINUTE = source.MINUTE


def binance(raw, lag):
    url = source.json_url(source.BINANCE,'/fapi/v1/klines',symbol='BTCUSDT',interval=f'{lag}m',
                          startTime=BEGIN,endTime=END-1,limit=1440//lag)
    payload = source.request(url)
    file=f'bn-{lag}m.json.gz'
    (raw/file).write_bytes(gzip.compress(payload,mtime=0))
    rs=json.loads(payload)
    assert len(rs)==1440//lag
    assert all(len(a)==12 and int(a[6])==int(a[0])+lag*MINUTE-1 for a in rs)
    meta=dict(venue='bn',kind=f'{lag}m',url=url,file=file,sha256=sha256(payload).hexdigest(),
              official='',rows=len(rs))
    prices=source.pd.DataFrame([[int(r[0]),*(float(v) for v in r[1:6])] for r in rs],columns=source.COLS)
    return [meta],prices


def run(out):
    source.START,source.END=BEGIN,END
    raw=out/'raw'
    raw.mkdir(exist_ok=False,parents=True)
    refs=[]
    with ThreadPoolExecutor(max_workers=6) as pool:
        prices={(v,i):pool.submit(fn,raw,i) for v,fn in [('okx',source.collect_ok),('bn',binance)]
                for i in (1,5)}
        funding={v:pool.submit(source.funding,raw,v) for v in ('okx','bn')}
        for (v,lag),result in prices.items():
            meta,f=result.result()
            source.np.testing.assert_array_equal(f.t,source.np.arange(BEGIN,END,lag*MINUTE))
            assert source.np.isfinite(f.values).all() and f.volume.gt(0).all()
            f.to_csv(out/f'{v}-{lag}m.csv.gz',index=False,compression=dict(method='gzip',mtime=0))
            refs.extend(meta)
            print(v,lag,len(f),flush=True)
        data=[]
        for v,result in funding.items():
            meta,f=result.result()
            refs.append(meta)
            data.append(f)
        source.pd.concat(data,ignore_index=True).to_csv(out/'funding.csv',index=False)
    source.pd.DataFrame(refs).to_csv(out/'sources.csv',index=False)


if __name__=='__main__':
    run(Path(sys.argv[1]))
