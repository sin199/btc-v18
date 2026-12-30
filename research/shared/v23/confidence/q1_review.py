"""Apply the one pre-specified Q1 rule to each chronological segment."""
from argparse import ArgumentParser
from pathlib import Path
import json
from c1_model import HERE,np,pd,H,D,STEP,DAY,END,save,digest
from walk import data_for
from labels import outcomes
from outcome import plans
from review import resample,summarize_entries,write_csv
from opportunity import fit,apply


def inspect(table,w,first):
    s=summarize_entries(table,w,first)
    ok=table.status=='filled'
    success=ok & table.net_win.eq(True)&table.forecast_hit.eq(True)
    s.update(joint=int(success.sum()),joint_share=float(success.mean()) if len(table) else None)
    return s


def run(folder,venue,period,out):
    q=pd.read_csv(folder/f'{venue}-{period}.csv.gz',float_precision='round_trip')
    b,ranges=data_for(period,venue)
    hits=[]
    for i,(start,end) in enumerate(ranges):
        print('Q1',venue,period,i+1,len(ranges),flush=True)
        if period=='recent':
            path=HERE/'q1weights'/(venue+'.json')
            if digest(path)!=json.loads((path.parent/'checksums.json').read_bytes())[path.name]:
                raise ValueError('modified Q1 deployment fit')
            model=json.loads(path.read_bytes())
        else:
            model=fit(b.iloc[max(0,start-END):start].reset_index(drop=True),venue)
        sub=q[(q.idx>=start)&(q.idx<end-H)]
        assert model['calibrated']<sub.t.iat[0] and len(sub)==end-H-start
        hits.append(apply(b,sub,model))
    calls=pd.concat(hits,ignore_index=True)
    assert np.array_equal(calls.t.values,q.t.values)
    assert (calls.calibrated<calls.t).all()
    assert np.all((calls.side==0)|(q.g2_30==calls.side))
    day=(q.t.values-STEP)//DAY
    n=int(day.max()-day.min()+1)
    w=resample(n) if n>=28 else None
    first=int(day.min())
    gate=json.loads((HERE/'weights/selection.json').read_bytes())
    tab=plans(b,q,gate['method'],'q1',calls.side.to_numpy())
    # Inspect the original and C1 comparators on exactly the same pricing definition.
    baseline=HERE/'results'/f'{venue}-{period}'
    dest=out/f'{venue}-{period}'
    dest.mkdir(parents=True,exist_ok=False)
    calls.to_csv(dest/'scores.csv.gz',index=False,float_format='%.12g',
                 compression={'method':'gzip','mtime':0})
    write_csv(tab,dest/'q1.csv')
    report=dict(venue=venue,period=period,n=len(calls),
        stages={k:int((calls.stage==j).sum()) for j,k in enumerate(
            ('missing','below','spacing','quota','confirmation','admitted'),-1)},
        q1=inspect(tab,w,first),
        long=inspect(tab[tab.side==1],w,first),short=inspect(tab[tab.side==-1],w,first))
    for tag in ('p98','original'):
        file=baseline/f'{tag}.csv'
        if not file.exists():
            continue
        t=pd.read_csv(file,float_precision='round_trip')
        stats=inspect(t,w,first)
        stats['coincident']=int(t.t.isin(tab.t).sum())
        stats['same_side']=int(len(t.merge(tab,on=['t','side'])))
        report[tag]=stats
    save(dest/'summary.json',report)
    return report


def pack(out):
    folder=out/'reference'
    folder.mkdir(exist_ok=False)
    for venue in ('okx','bn'):
        model=json.loads((HERE/'q1weights'/(venue+'.json')).read_bytes())
        l='year' if venue=='okx' else 'hold90'
        data=[json.loads((out/f'{venue}-{p}'/'summary.json').read_bytes())['q1'] for p in (l,'recent')]
        hist,recent=data
        ok=bool(hist['fills']>=100 and min(hist['long'],hist['short'])>=20 and
                hist.get('net_ci') and hist['net_ci'][0]>0 and hist.get('pf') and
                hist['pf']>1.05 and recent['net'] is not None and recent['net']>0)
        model.update(reference=data,entry_support=ok)
        f=folder/(venue+'.json')
        save(f,model)
        print(venue,digest(f),flush=True)


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    p.add_argument('folder',type=Path)
    p.add_argument('out',type=Path)
    p.add_argument('venue',choices=('okx','bn','pack'))
    a=p.parse_args()
    if a.venue=='pack':
        pack(a.out)
    else:
        for period in (('year','hold90','recent') if a.venue=='okx' else ('hold90','recent')):
            run(a.folder,a.venue,period,a.out)
