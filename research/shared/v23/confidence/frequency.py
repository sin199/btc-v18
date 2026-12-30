"""Count earlier selected closes without using their outcomes, then audit costs."""
from argparse import ArgumentParser
from pathlib import Path
import json
from c1_model import HERE, STEP, DAY, D, H, np, pd, digest
from walk import data_for
from review import interval, dist, resample
from calibration import FROZEN

TAGS=('okx-year','bn-hold90')


def require(ok,why):
    if not ok:
        raise ValueError(why)


def classify(clock,values):
    """values contains one signed selection or a zero per observed bar."""
    require(len(clock)==len(values) and np.isin(values,[-1,0,1]).all() and
            np.all(np.diff(clock)>0) and np.all(np.array(clock)%STEP==0),'bad clock or vote')
    seen={}
    result=[]
    for t,side in zip(clock,values):
        label='other'
        if side:
            prior=[seen.get(t-i*STEP) for i in range(1,6)]
            nearest=next((s for s in prior if s),None)
            label=('same' if nearest==side else 'opposite') if nearest else (
                'unknown' if None in prior else 'first')
        result.append(label)
        seen[t]=side
    return np.array(result)


def useful(n,d):
    return float(n/d) if d else None


def measured(mask,right,movement):
    n=int(mask.sum())
    above=mask&(movement>0)
    require(not np.any(above&~right),'wrong way exceeded costs')
    return dict(n=n,hits=int((mask&right).sum()),rate=useful((mask&right).sum(),n),
        net_wins=int(above.sum()),net_share=useful(above.sum(),n),
        net_mean=float(movement[mask].mean()) if n else None,
        right_but_short=int((mask&right&~above).sum()))


def move(side,price,end):
    delta=side*(end-price)
    return delta>0,(10000*delta-7*(end+price))/price


def segment(z,name,ref):
    venue,period=name.split('-')
    b,folds=data_for(period,venue)
    idx=np.concatenate([np.arange(start,stop-H) for start,stop in folds])
    t=z.t.values
    last=b.close.values[idx+6]
    require((t==b.t.values[idx]).all() and np.array_equal(b.close.values[idx],z.ref) and
        np.array_equal(last,z.end_30) and (z.fit_end<t).all() and
        np.array_equal(b.t.values[idx+2],t+2*STEP),'wrong entry or terminal candle')
    s=z.g2_30.values
    rank=z.bin_30.values
    groups=z.group_30.values
    expected=np.select([s==0,z.score_30.values*s<=0,rank>=3,rank==2],
                        ['quiet','split','select','aligned'],default='weak')
    require(np.array_equal(expected,groups) and np.isin(rank,[0,1,2,3,4]).all() and
            np.isin(s,[-1,0,1]).all() and np.array_equal(np.sign(last-z.ref.values),z.actual_30),
            'invalid screen')
    chosen=groups=='select'
    hits,net=move(s,z.ref.values,last)
    deferred,delayed=move(s,b.open.values[idx+2],last)
    kinds=classify(t,np.where(chosen,s,0))
    first=kinds=='first'
    overlap=(kinds=='same')|(kinds=='opposite')
    require(np.all(np.diff(t[first])>=6*STEP) and np.array_equal(first|overlap|(kinds=='unknown'),chosen),
            'ambiguous overlapping selections')
    days=(t-STEP)//DAY
    days=days-days.min()
    w=resample(365) if name=='okx-year' else None
    band={}
    for k,count in ref['scores']['30']['counts'].items():
        mask=(s!=0) if k=='g2' else (groups=='split') if k=='split' else (
            (rank==int(k))&(z.score_30.values*s>0))
        row=measured(mask,hits,net)
        require((row['n'],row['hits'])==(count['n'],count['hits']),'different reference')
        band[k]=row
    grouped={}
    samples={}
    for key,mask in [('all',chosen),('first',first),('overlap',overlap),('unknown',kinds=='unknown')]:
        scopes={'both':mask,'long':mask&(s==1),'short':mask&(s==-1)}
        record={}
        for label,keep in scopes.items():
            record[label]=dict(immediate=measured(keep,hits,net),later=measured(keep,deferred,delayed))
        if w is not None and key in ('first','overlap'):
            sample={k:dist(w,days,v*mask,mask) for k,v in [
                ('hits',hits),('wins',net>0),('mean_bp',net),
                ('later_hits',deferred),('later_wins',delayed>0),('later_mean_bp',delayed)]}
            samples[key]=sample
            record['ci']={k:interval(v) for k,v in sample.items()}
        grouped[key]=record
    delta=None
    if samples:
        delta={k:interval(v-samples['overlap'][k]) for k,v in samples['first'].items()}
    phase=[measured(chosen&(((t-t[0])//STEP)%6==i),hits,net) for i in range(6)]
    require(sum(r['n'] for r in phase)==int(chosen.sum()) and
        sum(r['hits'] for r in phase)==int((chosen&hits).sum()),'incomplete phase census')
    return dict(rows_sha256=ref['rows_sha256'],first=int(t[0]),last=int(t[-1]),n=len(z),groups=grouped,
        bands=band,phases=phase,first_minus_overlap_ci=delta,same=int((kinds=='same').sum()),
        opposite=int((kinds=='opposite').sum()))


def make():
    require(digest(HERE/'bands.json')==FROZEN,'changed bands')
    bands=json.loads((HERE/'bands.json').read_bytes())
    result={}
    for name in TAGS:
        src=HERE/'results'/name/'rows.csv.gz'
        ref=bands[name]
        require(digest(src)==ref['rows_sha256'],'changed direction rows')
        z=pd.read_csv(src,float_precision='round_trip')
        result[name]=segment(z,name,ref)
    return result


if __name__=='__main__':
    a=ArgumentParser(description=__doc__)
    a.add_argument('destination',type=Path)
    path=a.parse_args().destination
    data=make()
    with path.open('x') as f:
        f.write(json.dumps(data,sort_keys=True,separators=(',',':'),allow_nan=False)+'\n')
    print(digest(path))
