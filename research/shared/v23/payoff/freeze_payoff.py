"""Fit a full-clock return forecast and replay causal alert budgets."""
from concurrent.futures import ProcessPoolExecutor
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys

from sklearn.ensemble import HistGradientBoostingRegressor

HERE = Path(__file__).resolve().parent
WAVE = HERE.parent/'wave'
sys.path.insert(0,str(WAVE))
from clocks_wave import (np, pd, market, GROUPS, D, STEP, H, MINUTE, START, clocks, read,
                         pinned as verify_wave)

GZIP=dict(method='gzip',mtime=0)
SIDES=(1,-1)
RULES=('rank','worth','free')
PARAMS=dict(max_depth=3,max_iter=60,learning_rate=.06,max_bins=63,min_samples_leaf=180,
            l2_regularization=10,random_state=23,early_stopping=False)


def pin(*stages):
    verify_wave('CALLS', *(['RESULTS','AUDIT'] if stages else []))
    for name in ('INPUTS',*stages):
        subprocess.run(['sha256sum','--quiet','-c',name+'.sha256'],cwd=HERE,check=True)


def returns(tape, size, lag=2):
    k=(np.arange(size)+1)*5
    assert k.size and k[-1]+59<len(tape)
    quote=tape[k+lag,0].astype(np.int64)
    exit_px=tape[k+59,3].astype(np.int64)
    gross=(exit_px-quote)*10000./quote
    return gross,7*(1+exit_px/quote)


def model_json(fit):
    forests=[]
    for stage in fit._predictors:
        rows=stage[0].nodes
        forests.append([[int(a['feature_idx']),float(a['num_threshold']),
                         i if a['is_leaf'] else int(a['left']),i if a['is_leaf'] else int(a['right']),
                         float(a['value'])] for i,a in enumerate(rows)])
    return dict(intercept=float(fit._baseline_prediction.ravel()[0]),trees=forests)


def portable(model,data):
    out=np.full(len(data),model['intercept'],float)
    pos=np.arange(len(data))
    for nodes in model['trees']:
        a=np.asarray(nodes)
        j=np.zeros(len(data),int)
        for _ in range(3):
            j=np.where(data[pos,a[j,0].astype(int)]<=a[j,1],a[j,2],a[j,3]).astype(int)
        out+=a[j,4]
    return out


def admit(indices, proposed, credited, year, capped):
    last, today, used, credit=-6,-1,0,0
    states=[]
    for j,sent,old in zip(indices,proposed,credited,strict=True):
        credit+=int(old)
        day,bar=divmod(int(j),D)
        if day!=today:
            used,today=0,day
        if not sent:
            state='none'
        elif j-last<6:
            state='cooldown'
        elif used>=3:
            state='daily'
        elif capped and credit<=0:
            state='credit'
        else:
            last,used=j,used+1
            state='sent'
            if year in (2024,2025) and day in (364,454) and bar>=D-H:
                state='boundary'
            elif capped:
                credit-=1
        assert credit>=0
        states.append(state)
    return np.array(states)


def choose(p,cuts):
    z=np.sign(p).astype(int)
    sep=np.where(z>0,cuts[0],cuts[1])
    return (z!=0)&(abs(p)>=sep),z


def train(day,x,ready,valid,gross,fees,year):
    start,split,end=(day-275)*D,(day-60)*D,day*D
    window=np.arange(start,split-H)
    fit=window[valid[window]&ready[window]]
    horizon=fit[-1]+H
    assert horizon<split
    target=np.clip(gross[fit],-150,150)
    fitted=HistGradientBoostingRegressor(**PARAMS).fit(x.values[fit],target)
    model=model_json(fitted)
    c=np.arange(split,end-H)
    cal=c[ready[c]]
    scores=portable(model,x.values[cal])
    np.testing.assert_allclose(scores,fitted.predict(x.values[cal]),atol=1e-12,rtol=0)
    cuts=np.quantile(np.maximum(scores[:,None]*np.array(SIDES),0),.98,axis=0)
    hits,side=choose(scores,cuts)
    accepted=admit(cal,hits,np.zeros(len(cal),bool),year,False)=='sent'
    rows=[]
    for sign in SIDES:
        j=cal[accepted&(side==sign)&valid[cal]]
        mean=float((sign*gross[j]-fees[j]).mean()) if len(j) else None
        rows.append(dict(side=int(sign),n=len(j),avg=mean,enabled=bool(len(j)>=30 and mean>2)))
    model.update(dict(features=list(x),day=day,start=start,split=split,last=int(fit[-1]),
                 last_cal=int(cal[-1]),samples=len(fit),cuts=cuts.tolist(),calibration=rows,
                 train_hash=sha256(np.c_[fit,target].astype('<f8').tobytes()).hexdigest()))
    return model


def issue(group):
    venue,year,out=group
    b,ticks,valid,x=market(venue,year)
    a=clocks(b,x)
    ready=np.isfinite(a.values).all(1)
    end_training=range(275,len(a)//D,30)[-1]*D
    gross,fee=returns(ticks,end_training-H)
    olds=read(WAVE/'calls.csv.gz').query('venue == @venue and year == @year and old == "sent"')
    outrows,calibration=[],[]
    for day in range(275,len(a)//D,30):
        model=train(day,a,ready,valid,gross,fee,year)
        (out/'models'/f'{venue}-{year}-{day}.json').write_text(
            json.dumps(model,separators=(',',':'),sort_keys=True,allow_nan=False)+'\n')
        calibration.extend(dict(venue=venue,year=year,day=day,**r) for r in model['calibration'])
        base=day*D
        j=np.arange(base,min(base+30*D,len(a)-H))
        j=j[ready[j]]
        p=portable(model,a.values[j])
        raw,side=choose(p,model['cuts'])
        orig=np.isin(j,olds.j)
        active=raw|orig
        worth=raw&(abs(p)>=16)&np.where(side==1,model['calibration'][0]['enabled'],
                                                    model['calibration'][1]['enabled'])
        part=pd.DataFrame(dict(venue=venue,year=year,block=day,j=j[active],t=b.t.values[j[active]],
                            pred=p[active],vote=side[active],raw=raw[active],economic=worth[active],
                            old=orig[active]))
        outrows.append(part)
    q=pd.concat(outrows,ignore_index=True)
    q=q.merge(olds[['j','dual']],on='j',how='left',validate='1:1')
    q['dual']=q.dual.fillna(0).astype(int)
    assert (q.dual.ne(0)==q.old).all()
    np.testing.assert_array_equal(q.j[q.old],olds.j)
    for policy in RULES:
        requested=q.economic if policy=='worth' else q.raw
        q[policy]=admit(q.j,requested,q.old,year,policy!='free')
        if policy!='free':
            assert (q[policy].eq('sent').cumsum()<=q.old.cumsum()).all()
    print(venue,year,len(q),sum(q.old),sum(q['rank']=='sent'),sum(q.worth=='sent'),flush=True)
    return q,calibration


def run(out):
    pin()
    (out/'models').mkdir(parents=True,exist_ok=False)
    with ProcessPoolExecutor(max_workers=3) as pool:
        response=list(pool.map(issue,[(k,y,out) for k,y in GROUPS]))
    q=pd.concat([p[0] for p in response],ignore_index=True)
    assert sum(q.old)==6087
    q.to_csv(out/'calls.csv.gz',index=False,compression=GZIP)
    pd.DataFrame([r for _,part in response for r in part]).to_csv(out/'calibration.csv',index=False)


if __name__=='__main__':
    run(Path(sys.argv[1]))
