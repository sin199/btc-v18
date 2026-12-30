"""Produce costed entry ledgers and confidence reference tables without retuning."""
from c1_model import (HERE, V23, np, pd, D, DAY, STEP, GATES, HORIZONS, save, digest)
from walk import data_for
from outcome import metrics, plans, old_calls
from select_rules import screen
import argparse
from pathlib import Path
import json


def interval(values):
    values=np.asarray(values)
    ok=values[np.isfinite(values)]
    if len(ok)<9900:
        return None
    return list(np.percentile(ok,[2.5,97.5]).round(8))


def resample(days, n=10000):
    """Weights on whole UTC opening days. Keep the last partial block at exact length."""
    rng=np.random.default_rng(230630)
    m=(days+6)//7
    starts=rng.integers(0,days,size=(n,m))
    w=np.zeros((n,days),dtype=np.int16)
    row=np.arange(n)[:,None]
    for j in range(7):
        keep=starts[:,:((days-1-j)//7+1)]
        np.add.at(w,(row,(keep+j)%days),1)
    assert (w.sum(axis=1)==days).all()
    return w.astype(float)


def dist(w, idx, numer, denom):
    x=np.bincount(idx,weights=numer,minlength=w.shape[1])
    y=np.bincount(idx,weights=denom,minlength=w.shape[1])
    top,base=w@x,w@y
    return np.divide(top,base,out=np.full(len(top),np.nan),where=base>0)


def ratio(a,n):
    return float(a/n) if n else None


def profile(z,mask,side,truth,w=None,days=None,anchor=None):
    take=int(mask.sum())
    hit=truth==side
    n=int(np.sum(hit&mask))
    row=dict(total=len(z),n=take,hits=n,coverage=ratio(take,len(z)),acc=ratio(n,take),
             up=int(np.sum(mask&(side==1))),down=int(np.sum(mask&(side==-1))),
             up_hits=int(np.sum(mask&hit&(side==1))),down_hits=int(np.sum(mask&hit&(side==-1))),
             rising=int(np.sum(mask&(truth==1))),falling=int(np.sum(mask&(truth==-1))),
             reverse_hits=int(np.sum(mask&(truth*z.reverse.values>0))))
    if w is not None and take:
        rate=dist(w,days,hit&mask,mask)
        row['ci']=interval(rate)
        if anchor is not None:
            row['diff_ci']=interval(rate-anchor)
    return row


def bucket_name(z,method,h):
    side=z['g2_'+str(h)].values
    f=z[f'{method}_{h}'].values
    rank=z[f'{method}_bin{h}'].values
    return np.select([side==0,side*f<=0,rank>=3,rank==2],
                     ['quiet','split','select','aligned'],default='weak')


def check_g2(table,venue,period):
    if period not in ('hold90','recent'):
        return
    ref=pd.read_csv(V23/'d6'/'G2.csv')
    expected='90d' if period=='hold90' else 'dec18-28'
    for h in HORIZONS:
        match=ref[(ref.period==expected)&(ref.venue==venue)&(ref.minutes==h)&(ref['sample']=='all')].iloc[0]
        s=table[f'g2_{h}'].values
        y=table[f'y_{h}'].values
        d=table[f'd1_{h}'].values
        measures=dict(n=len(y),g2_calls=int((s!=0).sum()),g2_hits=int((s*y>0).sum()),
            d1_hits=int((d==y).sum()),g2_d1_hits=int(((s!=0)&(d==y)).sum()),
            g2_down=int((s<0).sum()),g2_up_hits=int(((s>0)&(y>0)).sum()),
            g2_down_hits=int(((s<0)&(y<0)).sum()))
        for key,val in measures.items():
            if int(match[key])!=val:
                raise ValueError((period,venue,h,key,val,match[key]))


def summarize(z,method,h,w,days):
    side=z[f'g2_{h}'].values
    truth=z[f'y_{h}'].values
    prior=z[f'd1_{h}'].values
    group=bucket_name(z,method,h)
    mask=side!=0
    take=screen(z,method,h)
    assert np.array_equal(group=='select',take)
    anchor=dist(w,days,(side==truth)&mask,mask) if w is not None else None
    summary={}
    for label,decision,filt in [
        ('d1',prior,np.ones(len(z),bool)),('g2',side,mask),('other',side,mask&~take),
        ('split',side,group=='split'),('weak',side,group=='weak'),
        ('aligned',side,group=='aligned'),('select',side,take),
        ('c1',np.sign(z[f'{method}_{h}'].values),z[f'{method}_{h}'].values!=0)]:
        row=profile(z,filt,decision,truth,w,days,anchor if label=='select' else None)
        row['same_d1']=int(((prior==truth)&filt).sum())
        row['missing_or_flat']=int((filt&(truth==0)).sum())
        summary[label]=row
    a,m=summary['select'],summary['g2']
    a['of_g2']=ratio(a['n'],m['n'])
    a['gain']=(a['acc']-m['acc']) if a['n'] and m['n'] else None
    a['supported']=bool(a['coverage']>=.03 and a.get('ci') and a['ci'][0]>.50
                        and a.get('diff_ci') and a['diff_ci'][0]>0)
    return summary


def summarize_entries(paths,w,first):
    row=metrics(paths)
    taken=paths[paths.status=='filled']
    if len(taken) and w is not None:
        days=(taken.t.values-STEP)//DAY-first
        row['net_ci']=interval(dist(w,days,taken.net.values,np.ones(len(taken))))
        row['win_ci']=interval(dist(w,days,taken.net_win.values.astype(int),np.ones(len(taken))))
    return row


def write_csv(table,file):
    table.to_csv(file,index=False,float_format='%.9f')


def review(folder,out,weights,period,venue):
    z=pd.read_csv(folder/f'{venue}-{period}.csv.gz',float_precision='round_trip')
    b,_=data_for(period,venue)
    selected=json.loads((weights/'selection.json').read_bytes())
    method,gate=selected['method'],selected['gate']
    check_g2(z,venue,period)
    utc=(z.t.values-STEP)//DAY
    days=utc-utc.min()
    count=int(days.max()+1)
    assert count=={'year':365,'hold90':90,'recent':11}[period]
    w=resample(count) if count>=28 else None
    report=dict(venue=venue,period=period,first=int(z.t.iat[0]),last=int(z.t.iat[-1]),
                method=method, gate=gate, n=len(z), directions={}, entries={})
    tag=out/f'{venue}-{period}'
    tag.mkdir(exist_ok=False,parents=True)
    monthly=[]
    key=(pd.to_datetime(z.t-STEP,unit='ms')).dt.strftime('%Y-%m')
    snapshots=z[['t','ref','fit_end']].copy()
    for h in HORIZONS:
        full=summarize(z,method,h,w,days)
        sparse=summarize(z.iloc[::h//5],method,h,None,None)
        report['directions'][str(h)]={'all':full,'sparse':sparse}
        snapshots[f'g2_{h}']=z[f'g2_{h}']
        snapshots[f'd1_{h}']=z[f'd1_{h}']
        snapshots[f'score_{h}']=z[f'{method}_{h}']
        snapshots[f'bin_{h}']=z[f'{method}_bin{h}']
        snapshots[f'group_{h}']=bucket_name(z,method,h)
        snapshots[f'actual_{h}']=z[f'y_{h}']
        snapshots[f'end_{h}']=z[f'close_{h}']
        for month,part in z.groupby(key):
            group=summarize(part,method,h,None,None)
            monthly.append(dict(month=month,h=h,n=len(part),
                **{f'{m}_{k}':group[m][k] for m in ('select','g2','other','d1') for k in ('n','hits','acc')}))
    snapshots['entry_gate']=z[f'{method}_{gate}']
    snapshots.to_csv(tag/'rows.csv.gz',index=False,float_format='%.12g',
                     compression={'method':'gzip','mtime':0})
    write_csv(pd.DataFrame(monthly),tag/'months.csv')
    for name in [*GATES,'original']:
        if name=='original' and period=='year':
            continue
        prior=None if name!='original' else old_calls(venue,b,z)
        path=plans(b,z,method,name,prior)
        if name=='original' and len(path):
            path=path[path.t>=z.loc[z[f'{method}_{gate}']>=0,'t'].min()]
        else:
            col=z[f'{method}_{name}'].values
            assert (col==4).sum()==len(path)
        stats=summarize_entries(path,w,int(utc.min()))
        stats['long_only']=metrics(path[path.side==1])
        stats['short_only']=metrics(path[path.side==-1])
        if name!='original':
            stats['stages']={k:int((col==j).sum()) for j,k in enumerate(
                ('no_signal','spacing','quota','no_confirmation','admitted'))}
            stats['stages']['missing_history']=int((col<0).sum())
        report['entries'][name]=stats
        if name in (gate,'original'):
            write_csv(path,tag/(name+'.csv'))
    save(tag/'summary.json',report)
    return report


def pack(out,weights,public):
    public.mkdir(exist_ok=False,parents=True)
    for v,long in [('okx','year'),('bn','hold90')]:
        m=json.loads((weights/(v+'.json')).read_bytes())
        results=[json.loads((out/f'{v}-{name}'/'summary.json').read_bytes()) for name in (long,'recent')]
        hist,short=[r['entries'][m['gate']] for r in results]
        approved=bool(hist['fills']>=100 and min(hist['long'],hist['short'])>=20
            and hist.get('net_ci') and hist['net_ci'][0]>0 and hist.get('pf') and hist['pf']>1.05
            and short['net'] is not None and short['net']>0)
        reference=[]
        for r in results:
            ref={k:r[k] for k in ('period','first','last','n')}
            ref['entry']=r['entries'][m['gate']]
            ref['horizons']=[{k:r['directions'][str(h)]['all'][k] for k in
                ('g2','weak','aligned','split','select')} for h in HORIZONS]
            reference.append(ref)
        m['reference']=reference
        m['entry_support']=approved
        save(public/(v+'.json'),m)
        print(v,digest(public/(v+'.json')))


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('folder',type=Path)
    p.add_argument('out',type=Path)
    p.add_argument('weights',type=Path)
    p.add_argument('public',type=Path)
    a=p.parse_args()
    for v in ('okx','bn'):
        for s in (('year','hold90','recent') if v=='okx' else ('hold90','recent')):
            print('replay',v,s,flush=True)
            review(a.folder,a.out,a.weights,s,v)
    pack(a.out,a.weights,a.public)
