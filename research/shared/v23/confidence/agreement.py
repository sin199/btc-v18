"""Describe agreement on fixed V23 records. No new calls, thresholds, or paths."""
from argparse import ArgumentParser
from pathlib import Path
import json
import math

from c1_model import DAY, H, HERE, HORIZONS, STEP, digest, np, pd
from field_audit import costs
from frequency import classify, measured, move, require
from review import dist, interval, resample
from walk import data_for

INPUT = {
    'year':('c75216143fc5d5dbcde18a4e318385aa3d7f3336f0766c714715a1dc956796c8',
            'c708a141eb1ae533b3f9268b9afe803c2decbbafbd17f6138741000314cf3cbb',
            '5e69c07dd77cce7f61a28efd23b2e2504cf95139365c0df257f74b022f1e8fdf'),
    'recent':('1bdb859e464376f49cd52dc407e08fe33eab71803b23fb130004e008d8837b6b',
              '6bb9fd87191f0db69629d9a5d5543a64c82fbee59ccc5ff9870c7b643168cfc3',
              'be9854bba15a5db7a92419c927fa831369163ef28492eefcd7ade7a29fa035b0')
}


def masks(sides, tags):
    """Use only published decisions in the current row. Quiet never confirms a side."""
    sides,tags = np.asarray(sides),np.asarray(tags)
    require(sides.shape == tags.shape and sides.ndim == 2 and sides.shape[1] == 3 and
            np.isin(sides,[-1,0,1]).all() and
            np.isin(tags,['quiet','weak','split','aligned','select']).all() and
            np.array_equal(sides==0,tags=='quiet'), 'invalid directions')
    selected = tags[:,0]=='select'
    agree = selected & (sides==sides[:,[0]]).all(axis=1)
    return dict(selected=selected, agree=agree, triple=agree & (tags=='select').all(axis=1))


def cohort(subsets, side, right, net, later, delayed, days, weights):
    base = subsets['selected']
    total = int(base.sum())
    out = {}
    for key,keep in subsets.items():
        require(not (keep & ~base).any(), 'new observation')
        missed = base & ~keep
        n = int(keep.sum())
        value = dict(now=measured(keep,right,net), later=measured(keep,later,delayed),
                     retained=n/total if total else None,
                     dropped_hits=int((missed & right).sum()), dropped_errors=int((missed & ~right).sum()),
                     up=measured(keep & (side==1),right,net), down=measured(keep & (side==-1),right,net))
        require(n+value['dropped_hits']+value['dropped_errors']==total and
                value['up']['n']+value['down']['n']==n, 'subgroup size')
        if weights is not None and n:
            rep = {k:dist(weights,days,keep*x,keep) for k,x in [('hit',right),('net',net)]}
            if key=='selected':
                ref = rep
            value['rate_ci'] = interval(rep['hit'])
            value['mean_ci'] = interval(rep['net'])
            value['delta_ci'] = {k:interval(x-ref[k]) for k,x in rep.items()}
        out[key]=value
    return out


def entries(plans, take):
    p=plans.loc[take]
    f=p.loc[p.status=='filled']
    require(p.status.isin(('filled','wait_stop','deviation','open_stop')).all() and
            p.net.notna().equals(p.status=='filled'),'wrong cancelled path')
    _,net=move(f.side.values,f.opening.values,f.exit.values)
    require(np.allclose(net,f.net.values,rtol=0,atol=1e-8),'archived net result differs')
    return dict(issues=len(p),cancelled=len(p)-len(f),**costs(net.tolist()))


def check(period):
    folder=HERE/'results'/('okx-'+period)
    records,summary,plans=[folder/n for n in ('rows.csv.gz','summary.json','p98.csv')]
    require(tuple(map(digest,(records,summary,plans)))==INPUT[period],'archived files changed')
    z=pd.read_csv(records,float_precision='round_trip')
    prior=json.loads(summary.read_bytes())
    p=pd.read_csv(plans,float_precision='round_trip')
    tape,folds=data_for(period,'okx')
    idx=np.concatenate([np.arange(a,b-H) for a,b in folds])
    t=z.t.values
    require(np.array_equal(t,tape.t.values[idx]) and np.array_equal(z.ref,tape.close.values[idx]) and
            (t>z.fit_end.values).all() and np.array_equal(t+2*STEP,tape.t.values[idx+2]),
            'wrong market or decision clock')
    for h in HORIZONS:
        y=z['actual_'+str(h)].values
        end=tape.close.values[idx+h//5]
        side=z['g2_'+str(h)].values
        rank=z['bin_'+str(h)].values
        score=z['score_'+str(h)].values
        expected=np.select([side==0,side*score<=0,rank>=3,rank==2],
                           ['quiet','split','select','aligned'],default='weak')
        require(np.array_equal(expected,z['group_'+str(h)]) and np.isin(rank,range(5)).all() and
                np.array_equal(t+h*60000,tape.t.values[idx+h//5]) and
                np.array_equal(end,z['end_'+str(h)]) and np.array_equal(np.sign(end-z.ref),y),
                'incorrect archived group or expiry')
        keep=expected=='select'
        ref=prior['directions'][str(h)]['all']['select']
        require((keep.sum(),(keep & (side*y>0)).sum())==(ref['n'],ref['hits']),'wrong control')
    def columns(name):
        return z[[name+'_'+str(h) for h in HORIZONS]].values
    groups=masks(columns('g2'),columns('group'))
    side=z.g2_30.values
    first=classify(t,np.where(groups['selected'],side,0))=='first'
    right,net=move(side,z.ref.values,z.end_30.values)
    later,delayed=move(side,tape.open.values[idx+2],z.end_30.values)
    days=(t-STEP)//DAY
    days-=days.min()
    weights=resample(365) if period=='year' else None
    report={}
    for name,use in [('all',np.ones(len(t),bool)),('first',first)]:
        report[name]=cohort({k:use & v for k,v in groups.items()},side,right,net,later,delayed,
                            days,weights)
    issued=z.entry_gate.values==4
    require(np.array_equal(t[issued],p.t.values) and np.array_equal(side[issued],p.side.values)
            and np.all(groups['selected'][issued]) and np.array_equal(right[issued],p.forecast_hit),
            'candidate list changed')
    report['plans']={k:entries(p,v[issued]) for k,v in groups.items()}
    control=prior['entries']['p98']
    base=report['plans']['selected']
    require((base['issues'],base['n'],base['wins'])==(control['issues'],control['fills'],control['wins'])
            and math.isclose(base['mean'],control['net'],abs_tol=1e-7), 'wrong fill comparison')
    return dict(n=len(t),sha256=list(INPUT[period]),**report)


if __name__=='__main__':
    parser=ArgumentParser(description=__doc__)
    parser.add_argument('output',type=Path)
    dest=parser.parse_args().output
    result={name:check(name) for name in INPUT}
    with dest.open('x') as f:
        f.write(json.dumps(result,allow_nan=False,sort_keys=True,separators=(',',':'))+'\n')
    print(digest(dest))
