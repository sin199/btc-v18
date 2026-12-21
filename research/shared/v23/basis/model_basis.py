"""Use prior spot closes to predict the two first-move classes at fixed issue times."""
import argparse
import json
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent
BASE = HERE.parent/'advance'
sys.path.insert(0, str(BASE))

from model import (D, H, STEP, TRAIN, CAL, END, SYMBOL, SIDES, market, guard,
                   inputs, first_touch, outcomes, np, pd, save, digest)
from transfer import tape, check
from core import scores
from sklearn.linear_model import LogisticRegression
from sklearn.preprocessing import StandardScaler
from scipy.special import expit

YEARS = (2024, 2025, 2026)
PRICE = [f'ret{n}' for n in (1,3,12,36,72,288)] + [
    f'{label}{n}' for n in (3,12,72) for label in ('loc','rms','volume')
] + ['day_sin','day_cos']
BASIS = ['spread','spread_delta','fast_slow','hour_six','deviation']
RULES = ('v23','price','basis','basis10','early','hour','long','short')


def verify(file):
    subprocess.run(['sha256sum','--quiet','-c',file],cwd=HERE,check=True)


def required():
    verify('INPUTS.sha256')
    verify('SPOT.sha256')
    guard()
    for manifest in ('CADENCE','FROZEN','PRIOR','PRIOR_LOCK'):
        check(manifest+'.sha256')


def read(year, venue, n):
    perp = (tape if year==2024 else market)(year,venue,n)
    index = YEARS.index(year)*END
    spot = pd.read_csv(HERE/'prices'/f'{venue}.csv.gz',float_precision='round_trip',
                       skiprows=range(1,index+1),nrows=n)
    np.testing.assert_array_equal(perp.t,spot.t)
    return perp,spot


def spread_fields(perp,spot,lag):
    if lag not in (1,2):
        raise ValueError('lag must refer to a prior closed candle')
    good = perp.volume.gt(0) & spot.volume.gt(0) & spot.close.gt(0)
    v = (10000*np.log(perp.close/spot.close)).where(good).shift(lag)
    mean12 = v.rolling(12).mean()
    return pd.DataFrame(dict(spread=v,spread_delta=v.diff(),fast_slow=v.rolling(3).mean()-mean12,
        hour_six=mean12-v.rolling(72).mean(),deviation=v-v.rolling(D).mean())).round(6)


def targets(perp):
    step,side = first_touch(perp)
    closing = outcomes(perp)['first']
    return np.where((step>=4)&(side==closing),closing,0)


def estimate(model,frame):
    arr = frame[model['fields']].to_numpy()
    z = np.clip((arr-model['mean'])/model['scale'],-5.,5.)
    return expit(z@np.array(model['coef']).T+model['intercept'])


def fit_pair(frame,y):
    scale = StandardScaler().fit(frame.values)
    x = np.clip(scale.transform(frame.values),-5.,5.)
    pair = dict(fields=list(frame),mean=scale.mean_.tolist(),scale=scale.scale_.tolist(),
                coef=[],intercept=[],positives=[])
    fits = []
    for side in SIDES:
        target = (y==side).astype(int)
        clf = LogisticRegression(C=.005,max_iter=1000,tol=1e-9).fit(x,target)
        assert clf.n_iter_.max()<1000
        pair['coef'].append(clf.coef_[0].tolist())
        pair['intercept'].append(float(clf.intercept_[0]))
        pair['positives'].append(int(target.sum()))
        fits.append(clf.predict_proba(x)[:,1])
    np.testing.assert_allclose(estimate(pair,frame),np.column_stack(fits),rtol=0,atol=1e-12)
    return pair


def fit(year,venue):
    perp,spot = read(year,venue,CAL)
    frame = inputs(perp)[PRICE].join(spread_fields(perp,spot,1))
    good = frame.notna().all(axis=1) & perp.volume.gt(0).rolling(H+1).min().shift(-H).eq(1)
    train = np.flatnonzero(good & (frame.index<TRAIN-H))
    cal = np.flatnonzero(good & (frame.index>=TRAIN) & (frame.index<CAL-H))
    assert train[-1]+H < TRAIN <= cal[0] and cal[-1]+H<CAL
    y = targets(perp.iloc[:TRAIN])[train]
    check_y = targets(perp.iloc[TRAIN:].reset_index(drop=True))[cal-TRAIN]
    artifact = dict(year=year,venue=venue,n_train=len(train),n_cal=len(cal),
                    fit_end=int(perp.t.iat[train[-1]+H]),cal_end=int(perp.t.iat[cal[-1]+H]),
                    first_test=int(perp.t.iat[-1]+STEP),order=list(SIDES))
    metrics = []
    for rule,columns in [('price',PRICE),('basis',PRICE+BASIS)]:
        pair = fit_pair(frame.iloc[train][columns],y)
        artifact[rule] = pair
        probs = estimate(pair,frame.iloc[cal])
        for j,s in enumerate(SIDES):
            metrics.append(dict(year=year,venue=venue,rule=rule,side=s,train=len(train),
                       n=len(cal),positive=int((check_y==s).sum()),
                       brier=float(np.mean((probs[:,j]-(check_y==s))**2))))
    return artifact,metrics


def choose(values,default):
    decisions = np.sign(values[:,0]-values[:,1])
    return np.where(np.isfinite(decisions)&(decisions!=0),decisions,default).astype(int)


def predict_group(artifact,perp,spot,dates):
    year,venue = artifact['year'],artifact['venue']
    folder = BASE/'prior' if year==2024 else BASE
    old = json.loads((folder/f'locked/{venue}{year}.json').read_text())['V23']
    idx = dates.i.to_numpy()
    np.testing.assert_array_equal(dates.t,perp.t.values[idx])
    assert dates.t.min()>=artifact['first_test']>artifact['cal_end']>artifact['fit_end']
    x = inputs(perp)
    previous, direction, _ = scores(old,x.iloc[idx].values)
    np.testing.assert_allclose(previous,dates[['v_up','v_down']],rtol=0,atol=1.e-12)
    old_side = dates.side.to_numpy()
    np.testing.assert_array_equal(choose(previous/old['cuts'],0),old_side)
    result = dates[['year','venue','i','t','original']].copy()
    result['v23'] = old_side
    result['early'] = choose(direction[:,[2,0]],old_side)
    result['hour'] = np.sign(x.ret12.values[idx]).astype(int)
    result.loc[result.hour==0,'hour']=result.loc[result.hour==0,'v23']
    result['long'],result['short'] = 1,-1
    for lag in (1,2):
        raw = spread_fields(perp,spot,lag)
        fields = x[PRICE].join(raw).iloc[idx]
        valid = fields.notna().all(axis=1).to_numpy()
        result[f'available{lag}'] = valid
        for rule in (['basis','price'] if lag==1 else ['basis10']):
            model = artifact['price' if rule=='price' else 'basis']
            rates = estimate(model,fields)
            rates[~valid] = np.nan
            result[rule+'_up'], result[rule+'_down'] = rates.T
            result[rule] = choose(rates,old_side)
    return result


def run(command,out,models):
    required()
    out.mkdir(parents=True,exist_ok=False)
    if command=='fit':
        metrics=[]
        for year in YEARS:
            for k in SYMBOL:
                artifact,checks=fit(year,k)
                save(out/f'{k}{year}.json',artifact)
                metrics.extend(checks)
        pd.DataFrame(metrics).to_csv(out/'calibration.csv',index=False)
        save(out/'lock.json',{p.name:digest(p) for p in sorted(out.glob('*.json'))})
        return
    dates=pd.read_csv(BASE/'frequency/calls.csv',float_precision='round_trip')
    signatures=json.loads((models/'lock.json').read_text())
    predictions=[]
    for (year,k),g in dates.groupby(['year','venue']):
        path=models/f'{k}{year}.json'
        assert signatures[path.name]==digest(path)
        artifact=json.loads(path.read_text())
        assert (artifact['year'],artifact['venue'])==(year,k)
        perp,spot=read(year,k,END)
        predictions.append(predict_group(artifact,perp,spot,g))
    signals=pd.concat(predictions,ignore_index=True)
    assert len(signals)==10061 and signals.original.sum()==1070
    signals.to_csv(out/'calls.csv',index=False)
    print(signals.groupby(['year','venue'])[['original','available1','available2']].sum())


if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('action',choices=['fit','predict'])
    p.add_argument('out',type=Path)
    p.add_argument('--models',type=Path,default=HERE/'weights')
    args=p.parse_args()
    run(args.action,args.out,args.models)
