"""Extract first public prints after fixed timestamps. Keep only the small, checkable brackets."""
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor,as_completed
from decimal import Decimal
from hashlib import sha256
from io import BytesIO
from zipfile import ZipFile
from clock_usdc import HERE,DAY,MIN,BEGIN,read,np,pd,Path,sys,subprocess,check

BASE = 'https://data.binance.vision/data/futures/um/daily/aggTrades/BTCUSDC/'
URL = BASE+'BTCUSDC-aggTrades-{}.zip'


def fetch(url):
    return subprocess.check_output(['curl','-fsS','--max-time','60','--retry','2',url])


def binary(raw,stamp):
    # Independent lookup by byte positions, using integer timestamps in the original CSV.
    lo = raw.index(b'\n')+1
    hi = len(raw)
    while lo<hi:
        start = raw.rfind(b'\n',lo-1,(lo+hi)//2)+1
        end = raw.index(b'\n',start)
        if int(raw[start:end].split(b',')[5])<stamp:
            lo = end+1
        else:
            hi = start
    def fields(offset):
        a = raw[offset:raw.index(b'\n',offset)].split(b',')
        return int(a[0]),int(a[5]),int(Decimal(a[1].decode())*10000)
    assert 0<lo<len(raw)
    prev = raw.rfind(b'\n',0,lo-1)+1
    return fields(prev)+fields(lo)


def extract(day,wanted):
    date = str(pd.Timestamp(day,unit='ms').date())
    url = URL.format(date)
    filename = url.split('/')[-1]
    signature = fetch(url+'.CHECKSUM').decode().split()
    body = fetch(url)
    digest = sha256(body).hexdigest()
    assert signature==[digest,filename]
    with ZipFile(BytesIO(body)) as z:
        assert z.namelist()==[filename[:-4]+'.csv']
        raw = z.read(z.namelist()[0])
    f = pd.read_csv(BytesIO(raw),usecols=[0,1,5])
    ids = f.iloc[:,0].to_numpy(dtype=np.int64)
    times = f.transact_time.values
    price = np.rint(f.price.values*10000).astype(np.int64)
    assert times[0]>=day and times[-1]<day+DAY
    assert (np.diff(times)>=0).all() and (np.diff(ids)>0).all() and (price>0).all()
    rows = []
    for stamp in sorted(wanted):
        i = times.searchsorted(stamp)
        assert 0<i<len(f)
        x = (ids[i-1],times[i-1],price[i-1],ids[i],times[i],price[i])
        assert x==binary(raw,stamp)
        assert times[i-1]<stamp<=times[i]
        rows.append([stamp,*x])
    return dict(date=date,url=url,sha256=digest,rows=len(f),lookups=len(rows)),rows


def run(out):
    check('DATA','LOCK','GRADE','RESULTS')
    a = read(HERE/'results/events.csv')
    scope = a[a.clock.isin(['native','mirror'])]
    jobs = defaultdict(set)
    for r in scope.itertuples():
        for lag in (0,15):
            x = r.t+r.delay*1000+lag*MIN
            jobs[x//DAY*DAY].add(x)
    print(len(jobs),'days',sum(map(len,jobs.values())),'instants',flush=True)
    traces,rows,errors = [],[],[]
    with ThreadPoolExecutor(max_workers=6) as pool:
        tasks = {pool.submit(extract,d,t):d for d,t in jobs.items()}
        for future in as_completed(tasks):
            try:
                rec,values = future.result()
                traces.append(rec)
                rows.extend(values)
            except Exception as e:
                errors.append(tasks[future])
                print(tasks[future],type(e).__name__,str(e)[:125],flush=True)
            if len(traces)%25==0:
                print(len(traces),'archives processed',flush=True)
    out.mkdir(exist_ok=False)
    pd.DataFrame(traces).sort_values('date').to_csv(out/'sources.csv',index=False)
    columns = ['due','before_id','before_ms','before_px','id','ms','px']
    pd.DataFrame(rows,columns=columns).sort_values('due').to_csv(out/'prints.csv',index=False)
    assert not errors,errors
    print(len(traces),len(rows),'checked')


if __name__=='__main__':
    run(Path(sys.argv[1]))
