"""Rebuild A1 calendars, then compare frozen side scores with causal offsets."""
import argparse
import json
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent
BASIS = HERE.parent / 'basis'
sys.path.insert(0, str(BASIS))
from model_basis import (BASE, D, STEP, H, END, TRAIN, CAL, SIDES, SYMBOL, YEARS,
                         verify, required, estimate, choose, inputs, np, pd)
from cadence import data
from model import rate, clocks, select, market

RULES = ('price', 'rolling60', 'prior', 'fixed60', 'v23', 'hour', 'long', 'short')
WINDOWS = {'A': (275,365), 'B': (365,455), 'C': (455,635)}


def check(name):
    subprocess.run(['sha256sum', '--quiet', '-c', name+'.sha256'], cwd=HERE, check=True)


def guard():
    check('INPUTS')
    required()
    for name in ['WEIGHTS', 'PREDICTIONS', 'FOLLOW_CALLS']:
        verify(name+'.sha256')


def tape(year, venue):
    b = data(year, venue)
    if year < 2026:
        b = pd.concat([b, market(year+1,venue,270*D)], ignore_index=True)
    assert len(b)==(365 if year==2026 else 635)*D
    assert b.t.diff().dropna().eq(STEP).all() and b.volume.ge(0).all()
    assert b.t.iat[CAL] == pd.Timestamp(f'{year}-09-17 00:05',tz='UTC').value//10**6
    return b


def load(year, venue):
    name=f'{venue}{year}.json'
    old=(BASE/'prior' if year==2024 else BASE)/'locked'/name
    a=json.loads(old.read_text())
    p=json.loads((BASIS/'weights'/name).read_text())
    assert a['venue']==p['venue']==venue and a['year']==p['year']==year
    assert a['test_start']==p['first_test'] and p['order']==list(SIDES)
    return a,p


def emit(year,venue):
    b=tape(year,venue)
    rec,p=load(year,venue)
    assert p['fit_end']<b.t.iat[TRAIN] and p['cal_end']<b.t.iat[CAL]==p['first_test']
    x=inputs(b)
    a=clocks(b,x)
    ix=np.arange(TRAIN,len(b))
    ok=x.loc[ix].notna().all(axis=1).to_numpy()
    strength=np.zeros((len(ix),2))
    strength[ok]=rate(rec['A1'],a.loc[ix[ok]])
    selected=[]
    for part in (ix<CAL, ix>=CAL):
        fired,_=select(strength[part],rec['A1']['cuts'],b.t.to_numpy()[ix[part]])
        selected.extend(ix[part][fired!=0])
    idx=np.asarray(selected)
    rates=estimate(p['price'],x.loc[idx])
    assert np.isfinite(rates).all() and rates.min()>0
    score=np.log(rates[:,0]/rates[:,1])
    day=idx//D
    fixed=np.median(score[day<275])
    n_up,n_down=p['price']['positives']
    prior=np.log(n_up/n_down)
    ratio=rate(rec['V23'],x.loc[idx])/rec['V23']['cuts']
    old=np.sign(ratio[:,0]-ratio[:,1]).astype(int)
    assert np.abs(old).min()==1
    rolling,counts=[],[]
    for d in day:
        history=score[(day<d)&(day>=d-60)]
        rolling.append(np.median(history) if len(history)>=20 else 0.)
        counts.append(len(history))
    sign=lambda v:np.where(v==0,old,np.sign(v)).astype(int)
    frame=pd.DataFrame(dict(year=year,venue=venue,i=idx,t=b.t.values[idx],day=day,
          p_up=rates[:,0],p_down=rates[:,1],score=score,n_up=n_up,n_down=n_down,
          prior_offset=prior,fixed_offset=fixed,rolling_offset=rolling,history=counts,
          price=sign(score),rolling60=sign(score-rolling),prior=sign(score-prior),
          fixed60=sign(score-fixed),v23=old,hour=sign(x.ret12.values[idx]),long=1,short=-1))
    frame['window']='warm'
    frame['scored']=False
    for w,(lo,hi) in WINDOWS.items():
        inside=(day>=lo)&(day<hi)
        frame.loc[inside,'window']=w
        frame.loc[inside & (idx<hi*D-H),'scored']=True
    # Warm-up scores only seed the historical median. No hindsight calls for those rows.
    frame.loc[~frame.scored,list(RULES)]=0
    return frame


def compare_history(calls):
    for w,path,n in [('A','predictions',1070),('B','forward90',657)]:
        frozen=pd.read_csv(BASIS/path/'calls.csv',float_precision='round_trip')
        old=frozen[frozen.original].sort_values(['year','venue','i'])
        new=calls[calls.window==w]
        assert len(old)==len(new)==n
        cols=['year','venue','i','t','price','v23','hour']
        pd.testing.assert_frame_equal(new[cols].reset_index(drop=True),old[cols].reset_index(drop=True))
        np.testing.assert_allclose(new[['p_up','p_down']],old[['price_up','price_down']],rtol=0,atol=1e-12)


def run(out):
    guard()
    all_scores=pd.concat([emit(y,k) for y in YEARS for k in SYMBOL],ignore_index=True)
    calls=all_scores[all_scores.scored].reset_index(drop=True)
    compare_history(calls)
    assert not calls.duplicated(['venue','t']).any()
    assert calls[list(RULES)].isin(SIDES).all().all()
    out.mkdir(parents=True,exist_ok=False)
    all_scores[~all_scores.scored][['year','venue','i','t','score']].to_csv(out/'context.csv',index=False)
    calls.to_csv(out/'calls.csv',index=False)
    print(calls.groupby(['window','year','venue']).history.agg(['size','min','max']))


if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('out',type=Path)
    run(p.parse_args().out)
