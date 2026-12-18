"""Post-result W03 volatility controls. No policy search or new alerts."""
import argparse
from pathlib import Path
from baseline import np,pd,D,bars,PERIODS
from forecast import (PARAMS,features,outcomes,StandardScaler,LogisticRegression,
                      HistGradientBoostingClassifier)
from replay import forecast_quality


def interval(diff,i,start,end):
    n = end-start
    draw = np.random.default_rng(190304).integers(n,size=(10000,(n+6)//7,1))
    idx = ((draw+np.arange(7))%n).reshape(10000,-1)[:,:n]
    day = i//D-start
    total = np.bincount(day,weights=diff,minlength=n)[idx].sum(1)
    count = np.bincount(day,minlength=n)[idx].sum(1)
    valid = count>0
    assert valid.sum()>=9900
    return np.quantile(total[valid]/count[valid],[.025,.975])


def fit(b,vol,cal,z,d):
    split = (d-30)*D
    tr = np.arange((d-90)*D,split-12)
    ix = z.i.to_numpy()
    assert tr[-1]+12<split<=cal.min() and cal.max()+12<d*D<=ix.min()
    y = outcomes(b[:split],tr).event
    sample = z[['i','venue','phase','seg','event','p_vol','p_event']].copy()
    sample['p_rate'] = outcomes(b[:d*D],cal).event.mean()
    scale = StandardScaler().fit(np.log(vol[tr]))
    model = LogisticRegression(C=.1,max_iter=1000,tol=1e-9)
    model.fit(scale.transform(np.log(vol[tr])),y)
    sample['p_log'] = model.predict_proba(scale.transform(np.log(vol[ix])))[:,1]
    tree = HistGradientBoostingClassifier(**PARAMS).fit(vol[tr],y)
    sample['p_tree'] = tree.predict_proba(vol[ix])[:,1]
    return sample


def main(folder,out):
    if not __debug__ or out.exists():
        raise RuntimeError('Enable assertions and use a new directory')
    s = pd.read_csv(folder/'scored.csv.gz',float_precision='round_trip')
    c = pd.read_csv(folder/'candidates.csv.gz',float_precision='round_trip')
    rows,forecasts = [],[]
    for k in ['bn','okx']:
        b = bars(k)
        vol = features(b)[['rv12','rv288']].to_numpy()
        for phase in ('main','earlier'):
            start,end,folds = PERIODS[phase]
            samples = []
            for d in folds:
                cal = c.loc[(c.venue==k)&(c.seg==d)&c.cal,'i'].values
                z = s[(s.venue==k)&(s.seg==d)]
                samples.append(fit(b,vol,cal,z,d))
            table = pd.concat(samples,ignore_index=True)
            forecasts.append(table)
            for d in [0,*folds]:
                grp = table if not d else table[table.seg==d]
                y = grp.event.to_numpy(float)
                for m,col in [('Vol','vol'),('CalRate','rate'),('LogVol','log'),
                              ('VolTree','tree'),('Event','event')]:
                    p = grp['p_'+col].values
                    diff = (y-p)**2-(y-grp.p_event.values)**2
                    lo,hi = interval(diff,grp.i.values,start,end) if not d else (np.nan,np.nan)
                    rows.append(dict(venue=k,phase=phase,seg=d,method=m,**forecast_quality(y,p),
                                     delta=diff.mean(),lo=lo,hi=hi))
    out.mkdir(parents=True)
    t = pd.DataFrame(rows)
    t.to_csv(out/'summary.csv',index=False,float_format='%.17g')
    pd.concat(forecasts).to_csv(out/'predictions.csv.gz',index=False,float_format='%.17g',
                                compression={'method':'gzip','mtime':0})
    print(t[t.seg==0].round(5).to_string(index=False))


if __name__=='__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('folder',type=Path)
    parser.add_argument('--output',required=True,type=Path)
    args = parser.parse_args()
    main(args.folder,args.output)
