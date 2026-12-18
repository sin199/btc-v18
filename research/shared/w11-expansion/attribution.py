"""Exploratory decomposition. Does not select or issue signals."""
from model11 import (np,pd,lag,roll,Path,read,D,N,variables,outcomes,datasets,prob)
from score11 import paired
from timing09 import upper_bound
from audit09 import universe
import sys


def ablate(b,k,year,ref):
    _,_,h,l,_,v,_ = b[:,:7].T
    x,m,quiet,_,_ = variables(k,b,None)
    _,y,_ = outcomes(b)
    ranges,volume = [],[]
    for size in [1,3,12,48]:
        ranges.append(np.log(1+1e4*(roll(h,size,'max')/roll(l,size,'min')-1)))
        volume.append(np.log(np.maximum(roll(v,size)/lag(roll(v,D),size),1e-12)))
    base = x['Vol'][0]
    valid = m['Vol']
    assert np.array_equal(valid[5*D:],m['Shape'][5*D:])
    j = ref.i.to_numpy(int)
    preds = dict(Vol=ref.Vol_pa.to_numpy(),Shape=ref.Shape_pa.to_numpy())
    for name,cols in [('Range',ranges),('Volume',volume),('Both',ranges+volume)]:
        mat = np.column_stack([base]+cols)
        pred = np.full(len(b),np.nan)
        for day in range(95,365,30):
            start,mid = (day-90)*D,(day-30)*D
            tr = np.flatnonzero((valid&np.isfinite(y))[start:mid-12])+start
            te = j[(j>=day*D)&(j<(day+30)*D)&valid[j]]
            pred[te] = prob(mat,y,tr,te,False)
        preds[name] = pred[j]
        np.testing.assert_array_equal(np.isfinite(pred[j]),np.isfinite(preds['Vol']))
    for group,mask in [('all',np.ones(len(j),bool)),('quiet',quiet[j])]:
        ix = mask & valid[j] & np.isfinite(y[j])
        t = y[j[ix]]
        for name,old in [('Range','Vol'),('Volume','Vol'),('Both','Vol'),('Shape','Both'),('Shape','Vol')]:
            v = (preds[old][ix]-t)**2
            w = (preds[name][ix]-t)**2
            delta = v-w
            low,high = paired(delta,j[ix]//D-95,270)
            yield dict(venue=k,year=year,group=group,model=name,ref=old,n=len(t),
                       brier_ref=v.mean(),brier=w.mean(),gain=delta.mean(),low=low,high=high)


def diagnostics(b,k,year,a):
    events = universe(b,95*D,N)
    for name,alt in [('Vol','Vol_Shape'),('Shape','Shape_Vol')]:
        x = a[a.method==name].set_index('i')
        z = a[a.method==alt].set_index('i')
        assert x.index.equals(z.index)
        daily = x.index.to_numpy()//D-95
        row = dict(venue=k,year=year,clock=name,sent=len(x),days=len(np.unique(daily)),
                   events=len(events),hits=x.hit.sum(),best=upper_bound(x.index,events,False),
                   early=x.early.sum(),best_early=upper_bound(x.index,events,True),
                   same_side=(x.side==z.side).sum(),large_n=int(x.realized50.sum()),
                   large_contrib=(x.gross*x.realized50).mean(),
                   rest_contrib=(x.gross*(1-x.realized50)).mean())
        assert row['hits']<=row['best'] and row['early']<=row['best_early']
        for key,v in [('gross',x.gross),('net',x.net_bp),('swap_gross_diff',x.gross-z.gross),
                      ('swap_accuracy_diff',x.correct.astype(int)-z.correct.astype(int)),
                      ('swap_hit_diff',x.hit.astype(int)-z.hit.astype(int))]:
            row[key] = v.mean()
            row[key+'_lo'],row[key+'_hi'] = paired(v.to_numpy(),daily,270)
        yield row


def run(src,dest):
    assert __debug__ and not dest.exists()
    ref = read(src/'predictions.csv.gz').query('i<@N')
    alerts = read(src/'alerts.csv.gz').query("period=='full'")
    factors,ceilings = [],[]
    for k,year,b,_ in datasets():
        filt = lambda frame:frame[(frame.venue==k)&(frame.year==year)]
        factors.extend(ablate(b,k,year,filt(ref)))
        ceilings.extend(diagnostics(b,k,year,filt(alerts)))
    ab = pd.DataFrame(factors)
    main = read(src/'paired.csv').query("period=='full' & target=='a' & model=='Shape'")
    verify = ab[ab.ref=='Vol'].query("model=='Shape'").merge(main,on=['venue','year','group'])
    assert len(verify)==8
    for field in ['n','gain','low','high']:
        np.testing.assert_allclose(verify[field+'_x'],verify[field+'_y'],rtol=0,atol=1e-14)
    dest.mkdir(parents=True)
    ab.to_csv(dest/'ablation.csv',index=False)
    pd.DataFrame(ceilings).to_csv(dest/'clocks.csv',index=False)


if __name__=='__main__':
    run(Path(sys.argv[1]),Path(sys.argv[2]))
