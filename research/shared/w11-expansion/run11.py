"""Offline implementation of the frozen W11 comparisons."""
from collections import defaultdict
import argparse
from model11 import (np,pd,D,F,Path,BANDS,INTEREST,W10,read,datasets,predict)
from score11 import score
from base10 import grid
from audit09 import universe,match,alerts,metrics,stress,ratio,net
from evaluate10 import funding,received


def times(b,i):
    return pd.to_datetime(b[np.asarray(i,int),0]+F,unit='ms',utc=True).strftime('%Y-%m-%dT%H:%MZ')


def policy(frames,clock,direction,lo,hi):
    g = frames[clock].loc[lo:hi-13]
    v = pd.DataFrame(dict(seg=g.day,side=np.sign(g.pd-.5),score=g.pa,cut=g.cut)).dropna()
    v['side'] = v.side.astype(int)
    anchor = grid.sent(v)
    if clock==direction:
        return v,anchor,anchor
    p = frames[direction].loc[v.index,'pd']
    assert np.isfinite(p).all()
    v['side'] = np.sign(p-.5).astype(int)
    sent = {j:int(v.at[j,'side']) for j in anchor if v.at[j,'side']}
    # A tie must not cause a second chance during the anchor's cooldown.
    assert sent.keys()==anchor.keys(), 'inspect any anchor ties before using W09 match'
    return v,sent,anchor


def replay(out,meta,frames,b,y,series):
    lo,hi = (d*D for d in BANDS[meta['period']])
    events = universe(b,lo,hi)
    assert all(b[i+2,5]>0 for _,_,_,slots in events for i in slots)
    dec = pd.DataFrame(index=np.arange(lo,hi-12)).assign(**meta)
    candidates = [(x,x,x) for x in frames]+[('Shape_Vol','Shape','Vol'),('Vol_Shape','Vol','Shape')]
    for name,clock,direction in candidates:
        ident = dict(**meta,method=name)
        v,sent,anchor = policy(frames,clock,direction,lo,hi)
        dec[name] = dec.index.map(sent).fillna(0).astype(int)
        e,hits,near = match(b,events,v,sent,anchor=anchor)
        e['utc'] = times(b,e.e)
        a = alerts(b,sent,v,hits,near)
        if len(a):
            i = a.i.to_numpy()
            assert all((b[i+z,5]>0).all() for z in (1,2,3,12))
            a['utc'] = times(b,i)
            a['quiet'] = y.loc[i,'quiet'].to_numpy()
            a['p_up'] = series[direction].loc[i,'pd'].to_numpy()
            a['realized50'] = y.loc[i,'a'].to_numpy()
            np.testing.assert_allclose(a.gross,y.loc[i,'g'].to_numpy()*a.side,atol=1e-9)
            a['reverse_net'] = net(a.entry,a.finish,-a.side)
            if meta['year']=='recent' and meta['period']=='main':
                funding(meta['venue'],b,a)
            out['alerts'].append(a.assign(**ident))
        out['events'].append(e.assign(**ident))
        for side in (0,1,-1):
            m = metrics(a,e,side)
            m['early_recall'] = ratio(m['early'],m['events'])
            cut = a if not len(a) or not side else a[a.side==side]
            if len(cut):
                m.update(ex_best_bp=ratio(cut.net_bp.sum()-cut.net_bp.max(),len(cut)-1),
                         reverse_bp=cut.reverse_net.mean(),quiet_calls=int(cut.quiet.sum()),
                         realized50=cut.realized50.mean())
                if 'funding_bp' in cut:
                    m.update(funding_missing=int(cut.funding_bp.isna().sum()),
                             crossings=int(cut.crosses.sum()),funded_bp=cut.funded_net_bp.mean(skipna=False))
            out['summary'].append(dict(**ident,**m))
        out['stress'].extend(dict(**ident,**r) for r in stress(b,a))
        out['receipt'].extend(dict(**ident,**received(a,e,d)) for d in (0,15,89,90))
    out['decisions'].append(dec.rename_axis('i').reset_index())


def evaluate(out,k,year,b,series,y,logs):
    meta = dict(venue=k,year=year)
    out['folds'].extend(logs)
    predictions = y.loc[series['Vol'].index].copy().assign(**meta)
    predictions['t_ms'] = b[predictions.index,0].astype('int64')+F
    for name,tab in series.items():
        for col in ['pa','pd']:
            predictions[name+'_'+col] = tab[col]
    out['predictions'].append(predictions.rename_axis('i').reset_index())
    for period,(start,stop) in BANDS.items():
        if stop*D>len(b):
            continue
        key = dict(**meta,period=period)
        frames = {name:tab for name,tab in series.items() if period=='main' or name not in INTEREST}
        score(out,key,frames,y)
        replay(out,key,frames,b,y,series)


def save(out,dest):
    dest.mkdir(parents=True)
    clean = read(W10/'results/summary.csv').query("method=='Clean' and period in ('prior','main','tail')")
    for name,items in out.items():
        if isinstance(items[0],pd.DataFrame):
            df = pd.concat(items,ignore_index=True)
            df.to_csv(dest/(name+'.csv.gz'),index=False,
                      compression=dict(method='gzip',mtime=0,compresslevel=6))
        else:
            df = pd.DataFrame(items)
            if name=='summary':
                df = pd.concat([df,clean.assign(year='recent')],ignore_index=True)
            df.to_csv(dest/(name+'.csv'),index=False)
        print(name,len(df),flush=True)


def run(dest):
    if dest.exists() or not __debug__:
        raise RuntimeError('Use a fresh directory and enable assertions')
    out = defaultdict(list)
    for k,year,b,buy in datasets():
        print(k,year,flush=True)
        evaluate(out,k,year,b,*predict(k,year,b,buy))
    save(out,dest)


if __name__=='__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('output',type=Path)
    run(parser.parse_args().output)
