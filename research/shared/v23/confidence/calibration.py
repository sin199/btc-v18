"""Fixed six-band C1 reference for displayed G2 calls only. Never choose a side here."""
import argparse
import json
from pathlib import Path
import numpy as np
import pandas as pd
from review import dist, interval, resample, ratio
from c1_model import HERE, STEP, HORIZONS, DAY, digest

BANDS=('split','0','1','2','3','4')
NAMES=('split','weak','weak','aligned','select','select')


def check(ok,why):
    if not ok:
        raise ValueError(why)


def cells(side,score,level,truth,declared=None):
    """-1 denotes quiet, 0 denotes split, otherwise ordinal + 1."""
    s,v,l,y=map(np.asarray,(side,score,level,truth))
    check(s.ndim==1 and s.shape==v.shape==l.shape==y.shape,'shape')
    check(np.isin(s,(-1,0,1)).all() and np.isfinite(v).all() and
          np.isin(l,range(5)).all() and np.isin(y,(-1,0,1)).all(),'invalid rows')
    band=np.where(s==0,-1,np.where(s*v<=0,0,l+1)).astype(int)
    if declared is not None:
        expected=np.asarray(NAMES+('quiet',))[band]
        check(np.array_equal(expected,np.asarray(declared)),'group mismatch')
    return band,s*y>0


def reference(counts):
    def smooth(row,fallback):
        n,h=row['n'],row['hits']
        check(0<=h<=n,'impossible count')
        return (h+1)/(n+2) if n else fallback
    base=smooth(counts['g2'],None)
    check(base is not None,'empty training set')
    return base,np.array([smooth(counts[k],base) for k in BANDS])


def assess(band,hit,prior=None,blocks=None,days=None):
    valid=band>=0
    out={}
    if blocks is not None:
        def ci(num,den):
            return interval(dist(blocks,days,num,den))
    for i,key in enumerate(BANDS+('g2',)):
        keep=valid if key=='g2' else band==i
        n=int(keep.sum())
        wins=int((keep&hit).sum())
        out[key]=dict(n=n,hits=wins,rate=ratio(wins,n))
        if blocks is not None and n:
            out[key]['ci']=ci(hit&keep,keep)
    report=dict(total=len(hit),quiet=int((~valid).sum()),counts=out)
    if prior is not None:
        base,prob=reference(prior['counts'])
        report['uniform']=base
        report['by_band']=dict(zip(BANDS,prob.tolist()))
        if valid.any():
            # For quiet rows turn each term into zero before daily reduction.
            p=prob[band]
            flat=(base-hit)**2*valid
            binned=(p-hit)**2*valid
            n=int(valid.sum())
            report.update(brier_flat=float(flat.sum()/n),brier_band=float(binned.sum()/n),
                          improvement=float((flat-binned).sum()/n),
                          ece=float(sum(abs(out[k]['hits']-out[k]['n']*q) for k,q in zip(BANDS,prob))/n))
            if blocks is not None:
                report['improvement_ci']=ci(flat-binned,valid)
    return report


def verify(report,original):
    for key in ('g2','select','weak','split','aligned'):
        cells_=[report['counts'][label] for label,g in zip(BANDS,NAMES) if g==key or key=='g2']
        for k in ('hits','n'):
            check(sum(c[k] for c in cells_)==original[key][k],f'{key} {k}')


def history(folder):
    data={}
    w=resample(365)
    selection=json.loads((HERE/'weights/selection.json').read_bytes())
    check(selection['method']=='response','unrecognized method')
    prev=None
    for tag in ('okx-development','okx-year','okx-recent','bn-hold90'):
        dev=tag=='okx-development'
        folder_=HERE/'results'/tag
        source=folder/'okx-development.csv.gz' if dev else folder_/'rows.csv.gz'
        columns=('g2_','response_','y_') if dev else ('g2_','score_','actual_','group_','bin_')
        z=pd.read_csv(source,float_precision='round_trip',
                      usecols=lambda c:c in ('t','fit_end') or c.startswith(columns))
        t=z.t.values
        # Twelve withheld labels at the end of each fold are never predictions.
        durations=[30]*11+[35] if dev or tag=='okx-year' else [11 if tag=='okx-recent' else 90]
        starts=t[0]+DAY*np.cumsum([0]+durations[:-1])
        target=np.concatenate([lo+STEP*np.arange(n*288-12) for lo,n in zip(starts,durations)])
        check(np.array_equal(t,target) and (z.fit_end<t).all(),'chronology')
        days=(t-STEP)//DAY
        days-=days[0]
        if tag.startswith('okx'):
            check(prev is None or t[0]>prev,'labels overlap')
            prev=t[-1]+max(HORIZONS)*60000
        if dev:
            check(len(t)==selection['development_rows'] and t[0]==selection['end']-365*DAY+STEP
                  and prev<=selection['end'],'development range')
        else:
            original=json.loads((folder_/'summary.json').read_bytes())
            check(original['first']==t[0] and original['last']==t[-1] and
                  original['method']=='response' and original['n']==len(z),'source period')
        band_stats={}
        trained_on={'okx-year':'okx-development','okx-recent':'okx-year'}.get(tag)
        long=tag=='okx-year'
        if long:
            check(days.max()==364,'day count')
        for h in map(str,HORIZONS):
            band,hit=cells(z['g2_'+h],z[('response_' if dev else 'score_')+h],
                           z[('response_bin' if dev else 'bin_')+h],
                           z[('y_' if dev else 'actual_')+h],None if dev else z['group_'+h])
            prior=data[trained_on]['scores'][h] if trained_on else None
            band_stats[h]=assess(band,hit,prior,w if long else None,days)
            if not dev:
                verify(band_stats[h],original['directions'][h]['all'])
        data[tag]=dict(first=int(t[0]),last=int(t[-1]),train=trained_on,scores=band_stats,
                       rows_sha256=digest(source))
    return data



FROZEN='d2b3ec84923a218c3df7ce4bcd45f5f1b6b0e16e9ab1db1e902f2e1b2aa4f3b6'


def field(folder):
    """Read a separately verified stream_check export. No history is refitted."""
    table=HERE/'bands.json'
    check(digest(table)==FROZEN,'reference changed')
    prior=json.loads(table.read_bytes())['okx-year']
    original=json.loads((folder/'summary.json').read_bytes())
    check(original['root']=='3d63d9654854da9095491b991b1cbcef3ff19258'
          and original['slots']==240 and original['first']>prior['last']+3600000,
          'unexpected observation period')
    rows=pd.read_csv(folder/'directions.csv',float_precision='round_trip')
    check(len(rows)==original['observed']*len(HORIZONS) and not rows.duplicated(['t','h']).any(),
          'duplicate or missing observation')
    report=dict(tip=original['tip'],train='okx-year',table=FROZEN,scores={})
    for h in HORIZONS:
        z=rows[rows.h==h]
        valid=z.truth.notna()
        source=original['directions'][str(h)]['all']
        check(len(z)==original['observed'] and valid.sum()==source['settled']
              and z.t.between(original['first'],original['last']).all()
              and ((z.t-original['first'])%STEP==0).all(),'observations mismatch')
        settled=z[valid]
        check((settled.in_time==True).all() and (settled.push+999<settled.issued+1800000).all()
              and (settled.due==settled.issued+60000*h).all()
              and (settled.end>=settled.due).all() and (settled.end<=settled.due+15000).all()
              and (settled.truth==np.sign(settled.end_price-settled.price)).all(),'unproven settlement')
        band,hit=cells(settled.g2,settled.c1,settled.level,settled.truth,settled.group)
        out=assess(band,hit,prior['scores'][str(h)])
        verify(out,source)
        report['scores'][str(h)]=dict(out,omitted=original['slots']-len(settled))
    return report


def to_bytes(obj):
    return (json.dumps(obj,sort_keys=True,allow_nan=False,separators=(',',':'))+'\n').encode()


def main():
    p=argparse.ArgumentParser()
    p.add_argument('folder',type=Path,help='walk.py folds, or reviewed stream_check output with --field')
    p.add_argument('--field',action='store_true')
    p.add_argument('output',type=Path)
    a=p.parse_args()
    report=field(a.folder) if a.field else history(a.folder)
    with a.output.open('xb') as f:
        f.write(to_bytes(report))
    if a.field:
        print(json.dumps(report['scores']['30']))
        return
    for tag in ('okx-year','okx-recent'):
        for h,row in report[tag]['scores'].items():
            print(tag,h,{k:v for k,v in row.items() if k not in ('counts','by_band')})
            if h=='30':
                for k,c in row['counts'].items():
                    print(k,round(row['by_band'].get(k,row['uniform']),5),c)


if __name__=='__main__':
    main()
