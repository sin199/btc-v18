"""Replay TRANSFER.md exactly. Older dates never supply live weights."""
import argparse
import json
from pathlib import Path

from c1_model import (np, pd, D, DAY, STEP, H, HORIZONS, HERE, save, digest,
                      validate)
from walk import blocks, run_block, data_for, older
from select_rules import screen
from outcome import plans, metrics, fee_bp
from review import (resample, summarize, summarize_entries, interval, dist,
                    profile, write_csv, bucket_name)
from transfer_inputs import checked, YEAR, BOUNDARY

METHOD, GATE = 'response', 'p98'
SELECTION = 'd647bffebdba5351982bf3b8bd9e61cc4ea83f7909b0c0a342264a43e879ddd8'
FOLD_LIST = list(blocks(365,730))


def fixed_choices():
    path=HERE/'weights/selection.json'
    j=json.loads(path.read_bytes())
    if digest(path)!=SELECTION or (j['method'],j['gate'])!=(METHOD,GATE):
        raise ValueError('selection changed')


def samples(b,later_only):
    validate(b)
    if len(b)!=(2 if later_only else 3)*YEAR or b.t.iat[-1]!=BOUNDARY or (
            older().t.iat[0]!=BOUNDARY+STEP):
        raise ValueError('incorrect chronology')
    if not later_only:
        yield '2022',b.iloc[:2*YEAR].reset_index(drop=True)
    yield '2023',b.iloc[-2*YEAR:].reset_index(drop=True)


def check_fold(b,z,start,stop):
    idx=np.arange(start,stop-H)
    if (len(z)!=len(idx) or not np.array_equal(z.idx,idx)
        or not np.array_equal(z.t,b.t.values[idx])
        or not np.array_equal(z.ref,b.close.values[idx])
        or not z.fit_end.eq(b.t.iat[start-1]).all()
        or not z.segment.eq(b.t.iat[start]).all()):
        raise ValueError('fold interval or anchor')
    for h in HORIZONS:
        prices=b.close.values[idx+h//5]
        if (not np.array_equal(z[f'close_{h}'],prices) or
            not np.array_equal(z[f'y_{h}'],np.sign(prices-z.ref))):
            raise ValueError('incorrect horizon or truth')


def hourly(b, start, stop):
    """Percentile of past-only displacements. Clock at end of each bar."""
    if start < 30*D+12 or stop<=start or stop>len(b):
        raise ValueError('invalid hour comparison')
    c=b.close.values
    t=np.arange(start-30*D,stop-H)
    movement=np.log(c[t]/c[t-12])
    threshold=float(np.quantile(np.abs(movement[:30*D]),.90))
    if not np.isfinite(threshold) or threshold<=0:
        raise ValueError('no usable hour threshold')
    live=movement[30*D:]
    return threshold,live


def enrich(b,z,eligible=None):
    folds=FOLD_LIST if eligible is None else eligible
    if eligible is not None and eligible!=[(i,j) for i,j in FOLD_LIST
                                  if (b.volume.iloc[i-YEAR:j]>0).all()]:
        raise ValueError('eligible folds must be determined by the complete input alone')
    expected=sum(j-i-H for i,j in folds)
    if len(b)!=2*YEAR or len(z)!=expected or not z.t.is_unique or not expected:
        raise ValueError('incomplete year or invalid available range')
    if eligible is None:
        validate(b)
    bounds,returns=[],[]
    off=0
    for start,stop in folds:
        validate(b.iloc[start-YEAR:stop].reset_index(drop=True))
        n=stop-start-H
        check_fold(b,z.iloc[off:off+n],start,stop)
        cutoff,move=hourly(b,start,stop)
        returns.extend(move)
        bounds.extend([cutoff]*n)
        off+=n
    out=z.copy()
    out['hour']=returns
    out['threshold']=bounds
    out['simple']=(np.abs(out.hour)>=out.threshold)&(out.hour*out.g2_30<0)
    if not np.array_equal(out.reverse.values,-np.sign(out.hour.values)):
        raise ValueError('wrong reversal direction')
    return out


def first_each(days,mask):
    idx=np.flatnonzero(mask)
    keep=np.zeros(len(days),bool)
    if len(idx):
        keep[idx[np.r_[True,days[idx[1:]]!=days[idx[:-1]]]]]=True
    return keep


def compare(z,w,days):
    truth=z.y_30.values
    # In-memory G2 sides are int8. Widen before multiplying them by 10,000 bp.
    side=z.g2_30.to_numpy(dtype=np.int64)
    take=screen(z,METHOD,30)
    simple=z.simple.values
    hit=truth==side
    daily=first_each(days,take)
    anchor=dist(w,days,(hit&take),take)
    report={}
    for key,mask in [('first_daily',daily),('simple',simple),('overlap',take&simple),
                     ('only_selected',take&~simple),('only_simple',simple&~take)]:
        report[key]=profile(z,mask,side,truth,w,days)
    for name,decide,mask in [('simple',side,simple),('reversal',z.reverse.values,take),
                             ('d1',z.d1_30.values,take)]:
        fit=(decide==truth)&mask&(decide!=0)
        ref=dist(w,days,fit,mask)
        common=mask&take
        after=int((hit&common&~fit).sum())
        before=int((fit&common&~hit).sum())
        n=int(mask.sum())
        report['vs_'+name]=dict(n=n,hits=int(fit.sum()),same_time=int(common.sum()),
            c1_only_right=after,other_only_right=before,ci=interval(anchor-ref),
            gain=(float(hit[take].mean()-fit[mask].mean()) if n and take.any() else None))
    if take.any():
        gross=fee_bp(side[take],z.ref.values[take],z.close_30.values[take],0)
        net=fee_bp(side[take],z.ref.values[take],z.close_30.values[take])
        report['movement']=dict(n=int(take.sum()),unfavourable=int((gross<=0).sum()),
            median_abs=float(np.median(abs(gross))),mean=float(gross.mean()),
            net_mean=float(net.mean()),net_wins=int((net>0).sum()))
    return report


def evaluate(b,q,period,folder,eligible=None):
    z=enrich(b,q,eligible)
    days=(z.t.values-STEP)//DAY
    first=int((b.t.iat[YEAR]-STEP)//DAY)
    days=days-first
    if days.min()<0 or days.max()>364 or (eligible is None and len(set(days))!=365):
        raise ValueError('incorrect opening day')
    w=resample(365)
    monthly=[]
    out=z[['t','ref','fit_end','hour','threshold','simple']].copy()
    key=pd.to_datetime(z.t-STEP,unit='ms').dt.strftime('%Y-%m')
    results={}
    for h in HORIZONS:
        dense=summarize(z,METHOD,h,w,days)
        sparse=summarize(z.iloc[::h//5],METHOD,h,None,None)
        if eligible is not None:
            dense['select']['coverage_planned']=dense['select']['n']/(YEAR-len(FOLD_LIST)*H)
            if len(eligible)<len(FOLD_LIST):
                dense['select']['supported']=None
        results[str(h)]={'all':dense,'sparse':sparse}
        out[f'g2_{h}']=z[f'g2_{h}']
        out[f'd1_{h}']=z[f'd1_{h}']
        out[f'bin_{h}']=z[f'{METHOD}_bin{h}']
        out[f'group_{h}']=bucket_name(z,METHOD,h)
        out[f'actual_{h}']=z[f'y_{h}']
        out[f'end_{h}']=z[f'close_{h}']
        for month,part in z.groupby(key):
            group=summarize(part,METHOD,h,None,None)
            monthly.append(dict(month=month,h=h,n=len(part),
                **{f'{m}_{k}':group[m][k] for m in ('select','g2','other','d1')
                   for k in ('n','hits','acc')}))
    path=plans(b,z,METHOD,GATE)
    if len(path)!=int((z[f'{METHOD}_{GATE}']==4).sum()):
        raise ValueError('plan count')
    entries=summarize_entries(path,w,first)
    for name,side in [('long_only',1),('short_only',-1)]:
        entries[name]=metrics(path[path.side==side])
    comparison=compare(z,w,days)
    folder.mkdir(parents=True,exist_ok=False)
    if period=='primary':
        known=json.loads((HERE/'results/okx-year/summary.json').read_bytes())
        if results!=known['directions'] or any(v!=known['entries'][GATE][k] for k,v in entries.items()):
            raise ValueError('primary replay differs')
        # Omit duplicate full yearly results and give row-level signal selection.
        out=out[['t','hour','threshold','simple','g2_30','group_30','actual_30']]
        summary=dict(period=period,n=len(z),comparisons=comparison)
    else:
        out['entry_gate']=z[f'{METHOD}_{GATE}']
        write_csv(pd.DataFrame(monthly),folder/'months.csv')
        write_csv(path,folder/'p98.csv')
        summary=dict(period=period,n=len(z),first=int(z.t.iat[0]),last=int(z.t.iat[-1]),
               method=METHOD,gate=GATE,directions=results,entries=entries,
               comparisons=comparison)
    if eligible is not None:
        summary.update(complete=len(eligible)==len(FOLD_LIST),planned=YEAR-len(FOLD_LIST)*H,
                        folds=len(eligible),available_days=len(set(days)))
    out.to_csv(folder/'rows.csv.gz',index=False,compression={'method':'gzip','mtime':0})
    summary['checksums']={p.name:digest(p) for p in sorted(folder.iterdir())}
    save(folder/'summary.json',summary)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('source',type=Path,help='directory with previously validated archive')
    p.add_argument('folds',type=Path,help='internal fold directory, with original okx-year.csv.gz')
    p.add_argument('dest',type=Path,help='new result directory')
    p.add_argument('--later-only',action='store_true')
    a=p.parse_args()
    fixed_choices()
    raw=checked(a.source,a.later_only)
    a.dest.mkdir(exist_ok=False,parents=True)
    for name,b in samples(raw,a.later_only):
        parts=[]
        for i,(start,stop) in enumerate(FOLD_LIST):
            print('cycle',name,'segment',i+1,'of',len(FOLD_LIST),flush=True)
            parts.append(run_block(b,start,stop,'okx','transfer',(METHOD,)))
        tab=pd.concat(parts,ignore_index=True)
        target=a.folds/f'okx-{name}.csv.gz'
        if target.exists():
            raise FileExistsError(target)
        tab.to_csv(target,index=False,compression={'method':'gzip','mtime':0})
        evaluate(b,tab,name,a.dest/name)
    primary,_=data_for('year','okx')
    old=pd.read_csv(a.folds/'okx-year.csv.gz',float_precision='round_trip')
    evaluate(primary,old,'primary',a.dest/'primary')
    print('completed',a.dest)


if __name__=='__main__':
    main()
