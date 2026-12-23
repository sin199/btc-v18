"""Read each requested index bar by its absolute UTC time and exact decimal text."""
from clocks import ROOT,sys,Path,verify,read,np,pd,MIN
from io import TextIOWrapper
from zipfile import ZipFile
from decimal import Decimal
from hashlib import sha256
import csv


def run(cache,out):
    verify('LOCK','INDEX')
    g = read(ROOT/'locked/events.csv.gz')
    trace = read(ROOT/'data/sources.csv')
    assert len(trace)==73 and trace.url.is_unique
    origin = int(pd.Timestamp('2022-09-01',tz='UTC').value//10**6)
    end = int(pd.Timestamp('2026-12-23',tz='UTC').value//10**6)
    ids = ((g.t.to_numpy()-origin)//MIN)[:,None]+np.arange(-65,-1)
    assert ids.min()>=0 and ids.max()<(end-origin)//MIN
    idx = np.unique(ids)
    lookup = np.full((end-origin)//MIN,-1,dtype=np.int64)
    lookup[idx] = np.arange(len(idx))
    hit = np.zeros(len(idx),bool)
    bars = np.zeros((len(idx),4),dtype=np.int64)
    for rec in trace.itertuples():
        name = rec.url.split('/')[-1]
        path = cache/name
        assert sha256(path.read_bytes()).hexdigest()==rec.sha256
        assert (cache/(name+'.CHECKSUM')).read_text().split()==[rec.sha256,name]
        with ZipFile(path) as z, z.open(z.namelist()[0]) as src:
            rd = csv.reader(TextIOWrapper(src))
            next(rd)
            for n,r in enumerate(rd,1):
                ts = int(r[0])
                assert ts%60000==0 and int(r[6])+1-ts==60000 and origin<=ts<end
                j = lookup[(ts-origin)//60000]
                if j<0:
                    continue
                assert not hit[j]
                hit[j] = True
                o,h,l,c = [int(Decimal(x)*100000000) for x in r[1:5]]
                bars[j] = (h,l,c,int(r[8])>0 and 0<l<=min(o,c)<=max(o,c)<=h)
            assert n==rec.rows
    raw = np.load(ROOT/'data/index.npz')
    exact = bars[lookup[ids]]
    np.testing.assert_array_equal(g.t,raw['t'])
    for i,name in enumerate(['high','low','close']):
        np.testing.assert_array_equal(exact[:,:,i],raw[name])
    np.testing.assert_array_equal(exact[:,:,-1].all(1),raw['valid'])
    proof = dict(files=len(trace),minutes=trace.rows.sum(),requested=len(idx),missing=sum(~hit),
                 windows=len(g),valid=sum(raw['valid']))
    print(proof)
    pd.DataFrame([proof]).to_csv(out,index=False)


if __name__=='__main__':
    run(Path(sys.argv[1]),Path(sys.argv[2]))
