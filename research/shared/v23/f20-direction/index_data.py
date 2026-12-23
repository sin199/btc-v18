"""Keep only the 64 public composite-index minutes available before each decision."""
from clocks import ROOT,Path,sys,subprocess,read,pd,np,verify,MIN
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from zipfile import ZipFile
from io import BytesIO

URL = 'https://data.binance.vision/data/futures/um/{}/indexPriceKlines/BTCUSDT/1m/BTCUSDT-1m-{}.zip'


def urls():
    for t in pd.date_range('2022-09-01','2026-11-01',freq='MS'):
        yield URL.format('monthly',t.strftime('%Y-%m'))
    for t in pd.date_range('2026-12-01','2026-12-22'):
        yield URL.format('daily',t.date())


def get(cache,url):
    p = cache/url.split('/')[-1]
    if not p.exists():
        data = subprocess.check_output(['curl','-fsS','--retry','2','--max-time','45',url])
        p.write_bytes(data)
    return p.read_bytes()


def decode(cache,url):
    data = get(cache,url)
    file = url.split('/')[-1]
    digest = sha256(data).hexdigest()
    assert get(cache,url+'.CHECKSUM').decode().split()==[digest,file]
    with ZipFile(BytesIO(data)) as z:
        assert z.namelist()==[file[:-4]+'.csv']
        a = pd.read_csv(z.open(z.namelist()[0]),usecols=[0,1,2,3,4,6,8],float_precision='round_trip')
    a.columns = ['ts','o','h','l','c','last','count']
    assert ((a.ts%MIN==0)&(a.ts+MIN-1==a['last'])).all()
    assert a.ts.is_unique and a.ts.is_monotonic_increasing
    tag = file[11:-4]
    assert pd.to_datetime(a.ts,unit='ms',utc=True).dt.strftime('%Y-%m' if len(tag)==7 else '%Y-%m-%d').eq(tag).all()
    o,h,l,c = np.rint(a[['o','h','l','c']].values.T*1.e8).astype(np.int64)
    valid = (a['count'].values>0)&(l>0)&(h>=o)&(h>=c)&(l<=o)&(l<=c)
    raw = np.column_stack((h,l,c,valid.astype(np.int64)))
    return dict(url=url,sha256=digest,rows=len(a),bad=int(sum(~valid))),a.ts.values,raw


def run(cache,out):
    verify('LOCK')
    cache.mkdir(exist_ok=True,parents=True)
    events = read(ROOT/'locked/events.csv.gz')
    need = events.t.values[:,None]-np.arange(65,1,-1)*MIN
    stamps,reverse = np.unique(need.ravel(),return_inverse=True)
    data = np.zeros((len(stamps),4),dtype=np.int64)
    available = np.zeros(len(stamps),bool)
    traces = []
    with ThreadPoolExecutor(5) as pool:
        for info,t,values in pool.map(lambda url:decode(cache,url),urls()):
            traces.append(info)
            _,i,j = np.intersect1d(stamps,t,assume_unique=True,return_indices=True)
            assert not available[i].any()
            data[i] = values[j]
            available[i] = True
    used = data[reverse].reshape(len(events),64,4)
    valid = (used[:,:,3]==1).all(1)
    out.mkdir(exist_ok=False)
    pd.DataFrame(traces).to_csv(out/'sources.csv',index=False)
    np.savez_compressed(out/'index.npz',t=events.t.values,high=used[:,:,0],low=used[:,:,1],close=used[:,:,2],valid=valid)
    totals = events.assign(index_ok=valid).groupby('period').agg(n=('t','size'),ok=('index_ok','sum'))
    totals.to_csv(out/'counts.csv')
    print(len(traces),'archives',sum(r['rows'] for r in traces),'minutes',len(stamps),'used',sum(~available),'missing')
    print(totals)


if __name__=='__main__':
    run(Path(sys.argv[1]),Path(sys.argv[2]))
