"""Reconstruct the direction and P&L independently with the Python feature implementation."""
import csv
import gzip
import json
from pathlib import Path
import sys
import numpy as np

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent/'w09-diagnosis'))
from grid import features, F

BASE=HERE/'audit-d1'

def records(name,k):
    with (BASE/'results'/name).open() as f:
        return [r for r in csv.DictReader(f) if r['venue']==k]


def test(k):
    model=json.loads((HERE.parents[2]/'web'/(k+'.json')).read_text())
    def load(name):
        with gzip.open(BASE/'inputs'/f'{k}-{name}.json.gz') as f:
            return np.array(json.load(f))
    swap,idx,mark=map(load,('swap','idx','mark'))
    assert np.array_equal(swap[:,0],idx[:,0]) and np.array_equal(mark[:,0],idx[:,0])
    b=np.column_stack([swap,idx[:,4],mark[:,4]])
    np.testing.assert_array_equal(b[:,0]+F,model['start']+np.arange(-287,738)*F)
    assert np.isfinite(b).all() and (b>0).all()
    _,x=features(b)
    def trend(n):
        p,a,beta=model['ema'][str(n)]
        out=[]
        for t,_,_,_,c,*_ in swap[288:]:
            if (t+F)%(n*F)==0:
                p=c
                a=(19*a+2*c)/21
                beta=(49*beta+2*c)/51
            out.append(int(p>a>beta)-int(p<a<beta))
        return out
    x=np.column_stack([x[288:],trend(12),trend(48)])
    z=np.clip(x/model['price']['rms'],-5,5)@model['price']['w']
    calls=records('gates.csv',k)
    signs=np.array([int(r['direction']) for r in calls])
    np.testing.assert_array_equal(np.sign(z),signs)
    assert len(calls)==737 and all(max(float(r['long']),float(r['short']))<float(r['cut']) for r in calls)
    assert all(int(r['raw'])==int(r['afterCooldown'])==0 for r in calls)
    outcomes=records('rows.csv',k)
    assert len(outcomes)==725
    i=np.arange(288,len(b)-12)
    s=signs[:-12]
    np.testing.assert_array_equal(s,[int(r['side']) for r in outcomes])
    np.testing.assert_allclose([float(r['finish']) for r in outcomes],b[i+12,4],rtol=0,atol=0)
    np.testing.assert_allclose([float(r['entry']) for r in outcomes],b[i+2,1],rtol=0,atol=0)
    for r in records('results.csv',k):
        side=int(r['side'])
        filter_side=(s==side) if side else np.ones(len(i),dtype=bool)
        delay=int(r['delay'])
        mask=filter_side.copy()
        if r['period'] in ['last24','onHour']:mask[:-288]=False
        if r['period']=='onHour':mask&=((b[i,0]+F)%(12*F)==0)
        a=b[i+1+delay//5,1]
        y=b[i+12,4]
        net=1e4*s*(y/a-1)-7*(1+y/a)-.001*s*(1-y/a)
        if delay==5:
            np.testing.assert_allclose(net,[float(row['net']) for row in outcomes],atol=1e-7,rtol=0)
        assert int(r['n'])==int(mask.sum())
        assert int(r['right'])==int((s[mask]*(y[mask]-a[mask])>0).sum())
        assert int(r['wins'])==int((net[mask]>0).sum())
        assert abs(float(r['net_bp'])-net[mask].mean())<1e-7
    print(k,'737 directions, 725 outcomes and 36 groups passed')


if __name__=='__main__':
    if not __debug__:raise RuntimeError('Assertions required')
    for venue in ('bn','okx'):test(venue)
