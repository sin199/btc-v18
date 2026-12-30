"""Q1 learns one score for conditional, directional and fee-positive paper outcomes."""
from argparse import ArgumentParser
from pathlib import Path
from c1_model import HERE,np,pd,H,D,STEP,DAY,CAL,END,SYMBOL,validate,save,digest
from core import features,probability
from train import fit_head
from labels import outcomes
from outcome import fee_bp
from walk import base


def oriented(x,columns,side):
    if side not in (-1,1) or len(columns)!=51 or x.shape[1]!=51:
        raise ValueError('Q1 feature or side')
    if side==1:
        return x
    y=x.copy()
    for j,k in enumerate(columns):
        if k=='body' or k.startswith(('ret','eff','loc')):
            y[:,j]*=-1
    for lhs,rhs in [('upper','lower'),('up_gap','down_gap')]:
        i,j=columns.index(lhs),columns.index(rhs)
        y[:,[i,j]]=x[:,[j,i]]
    return y


def labels(b):
    # Reading these forward price paths is permitted only in the fitting partition.
    y=outcomes(b)
    n=len(b)-H
    px=b.open.values[2:n+2]
    change=b.close.values[6:n+6]-b.close.values[:n]
    return {s:y[s]['valid'] & (change*s>0) & (fee_bp(s,px,y[s]['exit'])>0) for s in (1,-1)}


def predict(model,x):
    return np.column_stack([probability(model['head'],oriented(x,model['features'],s))[:,1]
                            for s in (1,-1)])


def fit(b,venue):
    validate(b)
    tr={END:275*D,CAL:215*D}[len(b)]
    train=np.arange(D,tr-H)
    calibration=np.arange(tr,len(b)-H)
    y=labels(b.iloc[:tr])
    raw=features(b)
    cols=list(raw.columns)
    x=raw.values
    z=np.concatenate([oriented(x[train],cols,s) for s in (1,-1)])
    truth=np.concatenate([y[s][train] for s in (1,-1)]).astype(int)
    assert train[-1]+H<tr and calibration[-1]+H<len(b)
    model=dict(version='V23-Q1',venue=venue,symbol=SYMBOL[venue],
               train_start=int(b.t.iat[0]),fit_end=int(b.t.iat[tr-1]),
               calibrated=int(b.t.iat[-1]),features=cols,
               head=fit_head('boost',z,truth,x[calibration[::12]]))
    vals=predict(model,x[calibration]).max(axis=1)
    model['cut']=float(np.quantile(vals,.98))
    return model


def admission(model,values,times,shown):
    if np.any(np.diff(times)!=STEP) or len(shown)!=len(times) or not np.isfinite(values).all():
        raise ValueError('Q1 signal sequence is inconsistent')
    side=np.sign(values[:,0]-values[:,1]).astype(int)
    raw=(side!=0)&(np.max(values,axis=1)>=model['cut'])
    k=np.arange(len(raw))
    count=np.r_[0,np.cumsum(raw)]
    spaced=raw&(k>=11)&(count[k]==count[np.maximum(k-11,0)])
    used=pd.Series(spaced).groupby((times-STEP)//DAY).cumsum().values
    stages=np.select([~raw,~spaced,used>3,side!=shown],[0,1,2,3],default=4)
    return stages,used,np.where(stages==4,side,0)


def apply(b,q,m):
    first=int(q.idx.iat[0])
    before=min(first-D,11)
    tape=b.iloc[first-before-D:int(q.idx.iat[-1])+1].reset_index(drop=True)
    if not np.array_equal(tape.t.values[D+before:],q.t.values):
        raise ValueError('Q1 timing does not align with the G2 decisions')
    scores=predict(m,features(tape).values[D:])
    clock=tape.t.values[D:]
    shown=np.r_[np.zeros(before,int),q.g2_30.values]
    stages,used,side=admission(m,scores,clock,shown)
    start=D if before<11 else 0
    side=side[before:].copy()
    stage=stages[before:].copy()
    side[:start]=0
    stage[:start]=-1
    return pd.DataFrame(dict(t=q.t.to_numpy(),fit_end=m['fit_end'],calibrated=m['calibrated'],
                        cut=m['cut'],long_score=scores[before:,0],short_score=scores[before:,1],
                        used=used[before:],stage=stage,side=side))


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    p.add_argument('out',type=Path)
    a=p.parse_args()
    a.out.mkdir(exist_ok=False,parents=True)
    for v in ('okx','bn'):
        model=fit(base(v),v)
        file=a.out/(v+'.json')
        save(file,model)
        print(v,model['cut'],model['head']['positive'],model['head']['samples'],digest(file),flush=True)
    save(a.out/'checksums.json',{p.name:digest(p) for p in sorted(a.out.glob('*.json'))})
