"""Collect public BTCUSDT trade brackets for the already-frozen timestamps."""
from concurrent.futures import ThreadPoolExecutor,as_completed
from hashlib import sha256
from collections import defaultdict
from io import BytesIO
from zipfile import ZipFile
from prints_usdc import URL,fetch,binary,read,HERE,DAY,MIN,Path,sys,pd,check


def extract(day,wanted):
    date = str(pd.Timestamp(day,unit='ms').date())
    url = URL.replace('BTCUSDC','BTCUSDT').format(date)
    filename = url.rsplit('/',1)[1]
    signature = fetch(url+'.CHECKSUM').decode().split()
    body = fetch(url)
    digest = sha256(body).hexdigest()
    assert signature==[digest,filename]
    with ZipFile(BytesIO(body)) as z:
        assert z.namelist()==[filename[:-4]+'.csv']
        raw = z.read(z.namelist()[0])
    del body
    rows = []
    for due in sorted(wanted):
        x = binary(raw,due)
        # For BTCUSDT the complete day can be large. Locate the boundary by
        # aggregate ID and read the bracket again using a CSV parser.
        pos = raw.index(b'\n'+str(x[0]).encode()+b',')+1
        end = raw.index(b'\n',raw.index(b'\n',pos)+1)
        f = pd.read_csv(BytesIO(raw[pos:end]),header=None)
        a,b = [(int(r[0]),int(r[5]),round(float(r[1])*10000)) for r in f.itertuples(index=False,name=None)]
        assert a+b==x and a[0]+1==b[0] and a[1]<due<=b[1]
        rows.append([due,*x])
    return dict(date=date,url=url,sha256=digest,rows=raw.count(b'\n')-1,lookups=len(rows)),rows


def run(out):
    check('DATA','LOCK','GRADE','RESULTS','PRINTS','RECEIPT')
    a = read(HERE/'results/events.csv')
    jobs = defaultdict(set)
    for r in a[a.clock=='reference'].itertuples():
        for lag in (0,15):
            x = r.t+r.delay*1000+lag*MIN
            jobs[x//DAY*DAY].add(x)
    print(len(jobs),'days',sum(map(len,jobs.values())),'instants',flush=True)
    out.mkdir(exist_ok=False)
    traces,rows,errors = [],[],[]
    with ThreadPoolExecutor(max_workers=4) as pool:
        tasks = {pool.submit(extract,d,t):d for d,t in jobs.items()}
        for future in as_completed(tasks):
            try:
                rec,values = future.result()
                traces.append(rec)
                rows.extend(values)
            except Exception as e:
                errors.append(tasks[future])
                print(tasks[future],type(e).__name__,str(e)[:125],flush=True)
            if len(traces)%10==0:
                print(len(traces),'archives processed',flush=True)
    pd.DataFrame(traces).sort_values('date').to_csv(out/'sources.csv',index=False)
    columns = ['due','before_id','before_ms','before_px','id','ms','px']
    pd.DataFrame(rows,columns=columns).sort_values('due').to_csv(out/'prints.csv',index=False)
    assert not errors,errors
    print(len(traces),len(rows),'checked')


if __name__=='__main__':
    run(Path(sys.argv[1]))
