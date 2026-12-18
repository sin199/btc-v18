"""Post-result amplitude checks at the same W05 times. Never issue or change actions."""
import argparse
from collections import defaultdict
from pathlib import Path
from market import np,pd,D,read_csv,market,baseline,check
from predict import available
from absorption import design
from study import write


def control(b,valid,scale,folds,z,records):
    parts = []
    for f in folds.itertuples():
        d = f.seg
        ii = np.flatnonzero(valid)
        ii = ii[(ii>=(d-60)*D)&(ii+12<(d-30)*D)]
        assert len(ii)==f.train and ii[-1]+12==f.last_label
        s = scale[ii]
        g = np.abs(b[ii+12,4]-b[ii+2,1])*1e4/b[ii+2,1]
        uncut = (g/s).mean()
        clipped = np.minimum(5,g/s).mean()
        assert (g/s>5).sum()==f.clip
        edges = np.percentile(s,[50,90,99])
        part = z[z.seg==d]
        i = part.i.values
        np.testing.assert_allclose(part.scale,scale[i])
        bucket = np.searchsorted(edges,scale[i],side='left')
        np.testing.assert_array_equal(bucket>0,part.high)
        records.append(dict(venue=f.venue,phase=f.phase,seg=d,n=f.train,factor=uncut,
              clipped=clipped,median=edges[0],p90=edges[1],p99=edges[2],maximum=s.max()))
        actual = np.abs(b[i+12,4]/b[i+2,1]-1)*1e4
        parts.append(pd.DataFrame(dict(venue=f.venue,phase=f.phase,seg=d,i=i,scale=scale[i],band=bucket,
                     outside=scale[i]>s.max(),fixed=part.Neutral.values!=0,actual=actual,
                     impact=part.ImpactUp.values+part.ImpactDown.values,
                     simple=uncut*scale[i],capped=clipped*scale[i])))
    return pd.concat(parts,ignore_index=True)


def report(k,phase,z,table):
    table['calls'].append(z[z.fixed])
    for sample,rows in [('ready',z),('fixed',z[z.fixed])]:
        for j,band in enumerate(['bottom50','50to90','90to99','top1','all']):
            a = rows if band=='all' else rows[rows.band==j]
            table['groups'].append(dict(venue=k,phase=phase,sample=sample,band=band,n=len(a),
                outside=a.outside.sum(),scale=a.scale.mean(),actual=a.actual.mean(),impact=a.impact.mean(),
                simple=a.simple.mean(),capped=a.capped.mean(),mae_impact=abs(a.actual-a.impact).mean(),
                mae_simple=abs(a.actual-a.simple).mean(),mae_capped=abs(a.actual-a.capped).mean()))
        if phase!='main':
            continue
        diff = abs(rows.actual-rows.impact)-abs(rows.actual-rows.simple)
        bins = diff.groupby(rows.i//D).agg(['sum','size']).reindex(range(275,365),fill_value=0)
        seed = np.random.default_rng(190508).integers(90,size=(10000,13,1))
        draw = ((seed+np.arange(7))%90).reshape(10000,-1)[:,:90]
        num,den = bins.values[draw].sum(1).T
        lo,hi = np.quantile(num[den>0]/den[den>0],[.0125,.9875])
        table['tests'].append(dict(venue=k,sample=sample,n=len(diff),diff_bp=diff.mean(),
                              lo=lo,hi=hi,valid=sum(den>0)))


def main(folder,out):
    if out.exists():
        raise FileExistsError(out)
    check()
    table = defaultdict(list)
    folds,decisions = read_csv(folder/'folds.csv'),read_csv(folder/'decisions.csv.gz')
    for k in ('bn','okx'):
        b,tape,_,_ = market(k)
        _,meta,_ = design(b,tape)
        valid = available(meta,baseline(k))
        for phase in ('main','earlier'):
            def take(x):
                return x[(x.venue==k)&(x.phase==phase)]
            z = control(b,valid,meta.scale.values,take(folds),take(decisions[decisions.ready]),table['fit'])
            report(k,phase,z,table)
    write(out,table)
    print(pd.DataFrame(table['tests']).to_string(index=False))


if __name__=='__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('folder',type=Path)
    p.add_argument('--output',type=Path,required=True)
    args = p.parse_args()
    main(args.folder,args.output)
