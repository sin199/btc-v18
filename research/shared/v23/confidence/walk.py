"""Chronological replay. Each output block depends on a fit strictly before it."""
from c1_model import (HERE,V23,d1,d6,l1,np,pd,D,H,CAL,END,STEP,HORIZONS,features,fit_all,
                    entry_masks,structure,levels,g2,digest,validate,METHODS,GATES,save)
from core import features as d1_features, probability, scores, select
from train import fit_head
import sys
sys.path.insert(0,str(V23 / "d6"))
from evaluate import extension as recent
from pathlib import Path
import argparse
import gzip
import hashlib
import io
import json


def older():
    raw = gzip.decompress((HERE/'inputs/okx-730.csv.gz').read_bytes())
    if hashlib.sha256(raw).hexdigest() != 'ae3bee2edc936c0e6d548a8374908ba6db719bf9c0d415f845952e97665a889a':
        raise ValueError('wrong OKX development archive')
    b = pd.read_csv(io.BytesIO(raw),float_precision='round_trip')
    validate(b)
    if len(b)!=730*D or b.t.iat[-1]!=d1.START:
        raise ValueError('wrong time span')
    return b


def base(venue):
    f,sha = {'okx':('okx.bin','5c453132c79422a9dd58ff3800177fc7affdaddfd93f758fbc6e97681c538e82'),
             'bn':('binance.bin','b6459caaea1f3a2dd162b1b13cc083129e080229901d9a81e201bd9b0fa3ee5f')}[venue]
    if digest(V23.parents[1]/f)!=sha:
        raise ValueError("wrong annual archive")
    return d1.archive(venue,END)


def fit_direction(b):
    x = d1_features(b).values
    heads=[]
    for h in HORIZONS:
        idx,y=d1.targets(b.close.values,h)
        if idx[-1]+h//5>=len(x):
            raise ValueError('label leakage')
        z=x[idx]
        heads.append([fit_head(kind,z,y,z[::137]) for kind in d1.FAMILIES])
    return heads


def fitted_linear(source,b):
    # Same method as d6/local.fit, applied to pre-archive folds as well.
    x = source.features(b)
    all_coefs = []
    for h in HORIZONS:
        idx,y = d6.targets(b.close.values,h)
        a = x[idx]
        rms = np.sqrt(np.mean(a*a,axis=0))
        rms[rms==0] = 1.
        z = a/rms
        g = z.T @ z/len(idx) + d6.RIDGE*np.eye(z.shape[1])
        all_coefs.append(np.round(np.linalg.solve(g,z.T @ y/len(idx))/rms,12))
    return np.array(all_coefs)


def g2_base(tape, train, venue):
    # No test labels and no newly fitted weights after the archive boundary.
    if train is not None:
        heads=fit_direction(train)
        d6w,lw=[fitted_linear(m,train) for m in (d6,l1)]
    else:
        heads=d1.load(venue)['heads']
        d6w,lw=[np.asarray(m.load(venue)['coef']) for m in (d6,l1)]
    z=d1_features(tape).values[D:]
    base=np.column_stack([np.where(sum(probability(h,z)[:,1] for h in pair)>1,1,-1)
                          for pair in heads])
    new,local=[d6._scores(m.features(tape)[D:],w) for m,w in ((d6,d6w),(l1,lw))]
    # Provide 12 preceding closes for G2 guard without voting on them.
    pad=lambda a: np.pad(a,((12,0),(0,0)))
    protected=g2(tape.iloc[D-12:].reset_index(drop=True),pad(base),pad(new),pad(local))[12:]
    return base,protected


def blocks(first,end):
    while first<end:
        upper=min(first+30,end)
        if end-upper < 15:
            upper=end
        yield first*D,upper*D
        first=upper


def data_for(period,venue):
    if period=='development':
        if venue!='okx':
            raise ValueError('development is OKX only')
        return older(),list(blocks(365,730))
    if period=='year':
        if venue!='okx':
            raise ValueError('annual check is OKX only')
        b = pd.concat([older().iloc[-END:],base(venue)],ignore_index=True)
        validate(b)
        return b,list(blocks(365,730))
    if period=='hold90':
        return base(venue),[(CAL,END)]
    if period=='recent':
        r=recent(venue)
        if venue=='okx':
            source=HERE/'inputs/okx-warm.csv'
            if digest(source)!='135983b1aaaf0a3253da3682f63206d15c51172645acee6e49cfd5b343eb8825':
                raise ValueError('incorrect warm-up file')
            r=pd.concat([pd.read_csv(source,float_precision='round_trip'),r],ignore_index=True)
            validate(r)
            return r,[(D+11,len(r))]
        # Binance has one warm-up day; exclude its first test day from entry
        # scoring because a missing pre-midnight mark could consume a daily slot.
        return r,[(D,len(r))]
    raise ValueError(period)


def run_block(b, start, end, venue, period, methods):
    frozen=period=='recent'
    train=(base(venue) if frozen else b.iloc[max(start-END,0):start]).reset_index(drop=True)
    assert train.t.iat[-1]<b.t.iat[start] and end<=len(b)
    pieces=fit_all(train,venue)
    pre=min(start-D,11)
    tape=b.iloc[start-D-pre:end-H].reset_index(drop=True)
    expect=b.t.values[start:end-H]
    idx=np.arange(start,end-H)
    assert np.array_equal(tape.t.values[D+pre:],expect)
    c=b.close.values
    raw_t=tape.t.values[D:]
    ranges=np.round(((tape.high-tape.low)/tape.close).rolling(12).mean().values[D:]*10000,6)
    x=features(tape).values[D:]
    base_s,protected=g2_base(tape,None if frozen else train,venue)
    s=structure(tape)
    out=pd.DataFrame(dict(t=expect,idx=idx,fit_end=int(train.t.iat[-1]),segment=int(expect[0]),
                           ref=c[idx],mean_range=ranges[pre:],reverse=-np.sign(c[idx]-c[idx-12]),
                           stop_up=s[1][D+pre:],stop_down=s[-1][D+pre:]))
    for j,h in enumerate(HORIZONS):
        out[f'd1_{h}']=base_s[pre:,j]
        out[f'g2_{h}']=protected[pre:,j]
        out[f'y_{h}']=np.sign(c[idx+h//5]-c[idx]).astype(int)
        out[f'close_{h}']=c[idx+h//5]
    for method in methods:
        m=pieces[method]
        score=x @ np.asarray(m['coef']).T
        rank=levels(score,m['cuts'])
        for j,h in enumerate(HORIZONS):
            out[f'{method}_{h}']=score[pre:,j]
            out[f'{method}_bin{h}']=rank[pre:,j]
        for gate, (raw,spaced,used) in entry_masks(score,rank,ranges,raw_t).items():
            out[f'{method}_{gate}']=np.select(
                [~raw,~spaced,~used,np.sign(score[:,0])!=protected[:,0]],
                [0,1,2,3],default=4)[pre:]
    if frozen and pre<11:
        # No extra warm-up for the first 11 raw gates. Do not invent prior
        # eligibility. Exclude that day's entry decisions in reporting.
        out.loc[out.index<D,[f'{method}_{g}' for method in methods for g in GATES]]=-1
    return out


def replay(period,venue,folder,method=None):
    if not method and period!='development':
        raise ValueError('choose with development only')
    methods=METHODS if method is None else (method,)
    b, ranges = data_for(period,venue)
    folder.mkdir(parents=True, exist_ok=True)
    parts=[]
    for k,(start,stop) in enumerate(ranges):
        print(venue,period,k+1,len(ranges),pd.Timestamp(b.t.iat[start],unit='ms'),flush=True)
        part=run_block(b,start,stop,venue,period,methods)
        parts.append(part)
    q=pd.concat(parts,ignore_index=True)
    if not q.t.is_monotonic_increasing or not q.t.is_unique or not (q.fit_end<q.t).all():
        raise ValueError('fold overlap')
    dest=folder/(venue+'-'+period+'.csv.gz')
    q.to_csv(dest,index=False,compression={'method':'gzip','mtime':0})
    print('done',dest.name,len(q),flush=True)
    return q


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('period',choices=('development','year','hold90','recent'))
    p.add_argument('venue',choices=('okx','bn'))
    p.add_argument('folder',type=Path)
    p.add_argument('--selection',type=Path)
    args=p.parse_args()
    selected=json.loads(args.selection.read_bytes())['method'] if args.selection else None
    replay(args.period,args.venue,args.folder,selected)
