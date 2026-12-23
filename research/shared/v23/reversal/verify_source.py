"""Fetch Binance USD-M files and compare against the pinned historical minute tape and rates."""
from io import BytesIO
from zipfile import ZipFile
from concurrent.futures import ThreadPoolExecutor

from freeze import sys,Path,sha256,subprocess,gather,read,np,pd


def fetch(r):
    def get(url):
        return subprocess.check_output(['curl','--fail','-sS','--max-time','40','--retry','3',url])
    name = r.url.split('/')[-1]
    assert r.url.startswith('https://data.binance.vision/data/futures/um/monthly/')
    blob = get(r.url)
    digest = sha256(blob).hexdigest()
    assert get(r.url+'.CHECKSUM').decode().split()==[digest,name]
    assert digest==r.official==r.sha256
    with ZipFile(BytesIO(blob)) as z:
        content = z.read(name[:-4]+'.csv')
    f = pd.read_csv(BytesIO(content),header=None if content[:1].isdigit() else 0,float_precision='round_trip')
    assert len(f)==r.rows
    return f


def run(out):
    src = read(gather.DATA/'sources.csv').query("month<'2023-01'")
    tape = gather.unpack()
    rates = read(gather.DATA/'funding.csv').set_index('time_ms')
    rows = []
    with ThreadPoolExecutor(5) as pool:
        records = list(src.itertuples())
        for r,f in zip(records,pool.map(fetch,records),strict=True):
            t = f.iloc[:,0].values
            if r.kind=='minutes':
                ix = (t-gather.FIRST)//60000
                assert np.all(t==gather.FIRST+ix*60000) and (np.diff(ix)==1).all()
                use = (ix>=0)&(ix<len(tape))
                x = np.rint(f.iloc[:,[1,2,3,4,5,9]].values*1e4)
                x[:,4:] = np.rint(f.iloc[:,[5,9]].values*1000)
                np.testing.assert_array_equal(x[use],tape[ix[use]])
            else:
                assert r.kind=='rate'
                use = np.isin(t,rates.index)
                np.testing.assert_allclose(f.last_funding_rate.values[use],rates.loc[t[use],'rate'],rtol=0,atol=1e-15)
            rows.append(dict(month=r.month,kind=r.kind,verified=r.sha256,matched=int(sum(use))))
    result = pd.DataFrame(rows)
    totals = result.groupby('kind').matched.sum()
    assert totals['minutes']==len(tape) and totals['rate']==len(rates)
    print(totals,flush=True)
    result.to_csv(out,index=False)


if __name__=='__main__':
    run(Path(sys.argv[1]))
