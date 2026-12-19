"""Checked one-minute data, frozen historical decisions and actual archived signal algorithms."""
import csv
import gzip
import json
from hashlib import sha256
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent/'v22-first'))
from tape import np,pd,read,tape,T,M,F,D,N,CUT,START,END,ROOT
from source22 import net

DAY = D*F
DEC18 = T+N*F+40*3600000
SNAP = T+(N+3*D)*F
assert pd.Timestamp(DEC18,unit='ms',tz='UTC').tz_convert('Asia/Shanghai').strftime('%F %R')=='2026-12-18 00:00'
assert SNAP-DEC18==32*3600000


def local(ts):
    return pd.to_datetime(ts,unit='ms',utc=True).tz_convert('Asia/Shanghai').strftime('%Y-%m-%d %H:%M')


def validate():
    with (HERE/'inputs/sources.csv').open() as f:
        manifest = list(csv.DictReader(f))
    assert sorted(r['file'] for r in manifest)==sorted(p.name for p in (HERE/'inputs').glob('*.gz'))
    for r in manifest:
        with gzip.open(HERE/'inputs'/r['file']) as fp:
            blob = fp.read()
        assert sha256(blob).hexdigest()==r['sha256']


def public(k,kind,step):
    a=[]
    for file in sorted((HERE/'inputs').glob(f'{k}-{kind}-{step}-*.json.gz')):
        with gzip.open(file) as stream:
            v=json.load(stream)
        if k=='okx':
            assert v['code']=='0' and all(r[-1]=='1' for r in v['data'])
            v=v['data'][::-1]
        a.extend(v)
    rows=np.array(a,float)
    np.testing.assert_array_equal(rows[:,0],np.arange(T+N*F,SNAP,step*M))
    return rows


def load_market(k,legacy):
    b,p,q,d,calls=tape(k)
    minute=public(k,'swap',1)[:,1:5]
    five=public(k,'swap',5)
    grouped=minute.reshape(-1,5,4)
    np.testing.assert_array_equal(five[:,1:5],np.column_stack([grouped[:,0,0],grouped[:,:,1].max(1),
                                                            grouped[:,:,2].min(1),grouped[:,-1,3]]))
    np.testing.assert_array_equal(p[N*5:],minute[:len(p)-N*5])
    m=np.vstack([p[:N*5],minute])
    assert np.isfinite(m).all() and (m>0).all()
    o,h,l,c=m.T
    assert (h>=np.maximum(o,c)).all() and (l<=np.minimum(o,c)).all()
    for col,item in [(7,'idx'),(8,'mark')]:
        np.testing.assert_array_equal(b[N:,col],public(k,item,5)[:END-N,4])
    rec=pd.DataFrame(json.loads((legacy/f'{k}.json').read_text())).set_index('i')
    np.testing.assert_array_equal(rec.index,np.arange(CUT,N+3*D))
    np.testing.assert_array_equal(rec.price,m[(rec.index+1)*5-1,3])
    old=read(ROOT/'codex-b/versions/results/decisions.csv.gz').query('venue==@k').set_index('i')
    np.testing.assert_array_equal(old.index,np.arange(CUT,N-12))
    rec['V15']=rec.signal
    rec['V17.1']=rec.signal.where(rec['pass']==True,0).shift(1,fill_value=0)
    rec['Radar']=rec.radar
    for v in ['V15','V17.1','Radar']:
        np.testing.assert_array_equal(rec.loc[old.index,v],old[v])
    if k=='bn':
        frame=pd.DataFrame(json.loads((legacy/'trend.json').read_text())).set_index('i')
        rec['V16']=frame.started.reindex(rec.index,fill_value=0)
        np.testing.assert_array_equal(rec.loc[old.index,'V16'],old.V16)
    return b,m,q,d,calls,rec
