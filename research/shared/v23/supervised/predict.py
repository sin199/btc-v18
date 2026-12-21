"""Load frozen V23 weights and return one observation from strictly closed candles."""
import argparse
import json
import numpy as np
import pandas as pd
from core import (STEP, D, HISTORY, HERE, RULE, SYMBOL,
                  select, digest, scores, features, stop_price, plan, validate, EPS)
LOCK = '12900958057c2e190941ac799df8af37675965c072d8d289122ec8e594163dff'


def load(venue, folder=HERE/'frozen'):
    if digest(folder/'lock.json') != LOCK:
        raise ValueError('unexpected calibration lock')
    name=venue+'.json'
    if digest(folder/name)!=json.loads((folder/'lock.json').read_text())[name]:
        raise ValueError('weights changed')
    model=json.loads((folder/name).read_text())
    if (model['venue']!=venue or model['symbol']!=SYMBOL[venue] or model['clock']!=RULE
            or model['score_order']!=['long','short']):
        raise ValueError('wrong model or clock')
    return model


def score_rows(model,b,start,end):
    x=features(b)
    if list(x)!=model['features'] or start<HISTORY or end>len(b) or end<=start:
        raise ValueError('inference range/schema')
    return scores(model,x.iloc[start:end].values)


def latest(venue,b,asof,folder=HERE/'frozen'):
    """asof is a trusted exchange timestamp. Input t is close time in milliseconds."""
    if not isinstance(asof,(int,np.integer)):
        raise ValueError('integer exchange clock required')
    if 'venue' not in b or not b.venue.eq(venue).all():
        raise ValueError('venue mismatch')
    validate(b)
    m=load(venue,folder)
    t=int(b.t.iat[-1])
    if t>asof or asof>=t+STEP or t<=m['calibration_end']:
        raise ValueError('future, stale or pre-freeze-range input')
    # Start from a prior UTC open-day boundary preceded by a full feature window.
    # A gap of >=6 bars before its first candidate makes any earlier cooldown irrelevant.
    day=(t-STEP)//(D*STEP)
    anchor=max((day-1)*D*STEP,m['calibration_end'])+STEP
    starts=np.flatnonzero((b.t.values-STEP)%(STEP*D)==0)
    starts=starts[(starts>=HISTORY)&(b.t.values[starts]<=anchor)&
                  (b.t.values[starts]>m['calibration_end'])]
    if not len(starts):
        raise ValueError('need 288 warm-up bars, prior complete UTC day and current day')
    a=int(starts[0])
    joint,p,q=score_rows(m,b,a,len(b))
    raw=joint/np.array(m['cuts'])
    candidate=(raw.max(axis=1)>=1)&(raw[:,0]!=raw[:,1])
    for start in starts[::-1]:
        if (not candidate[start-a:start-a+5].any() or
                b.t.iat[start]-STEP==m['calibration_end']):
            break
    else:
        raise ValueError('ambiguous prior cooldown: provide longer history')
    sent,why=select(joint[start-a:],m['cuts'],b.t.values[start:])
    s=int(sent[-1])
    result=dict(venue=venue,symbol=SYMBOL[venue],version=m['version'],t=t,observed_ms=int(asof),
                age_ms=int(asof-t),valid_before=t+STEP,side=s,reason=why[-1],
                decision='conditional' if s else 'watch',scores={},plan=None)
    for j,key in enumerate(['long','short']):
        result['scores'][key]=dict(early=float(p[-1,2-2*j]),entry_given_early=float(q[-1,j]),
                                   joint=float(joint[-1,j]),cut=m['cuts'][j])
    if s:
        result['plan']=dict(**plan(b.close.iat[-1],stop_price(b,s).iat[-1],s),
            wait_start=t, entry_open_ms=t+STEP, deadline_ms=t+12*STEP,target_move_bp=45,
            cancel_on_wait_touch=True)
    return result


def check_open(signal,venue,waiting,price,open_ms):
    """One opening print only. Waiting candle is the entire interval [T,T+5m)."""
    p=signal['plan']
    if (not p or signal['venue']!=venue or waiting['venue']!=venue or
        open_ms!=p['entry_open_ms'] or waiting['t']!=open_ms or
        not signal['t']<=signal['observed_ms']<open_ms):
        raise ValueError('inactive or wrong plan, venue or time')
    lo,hi=waiting['low'],waiting['high']
    if not np.isfinite([price,lo,hi]).all() or not 0<lo<=hi or price<=0:
        raise ValueError('invalid entry data')
    s=p['side']
    if s*((lo if s==1 else hi)-p['stop'])<=EPS:
        return 'wait_stop'
    if s*(price-p['stop'])<=EPS:
        return 'open_stop'
    if abs(price-p['reference'])>p['reference']*.0015+EPS:
        return 'deviation'
    return 'filled'


if __name__=='__main__':
    ap=argparse.ArgumentParser()
    ap.add_argument('venue',choices=SYMBOL)
    ap.add_argument('csv')
    ap.add_argument('--exchange-ms',type=int,required=True)
    args=ap.parse_args()
    print(json.dumps(latest(args.venue,pd.read_csv(args.csv,float_precision='round_trip'),
                            args.exchange_ms),indent=2,allow_nan=False))
