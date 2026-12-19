"""Checks not relying on the first blocker string or the JS event counter."""
from pathlib import Path
import json,sys
import pandas as pd
import numpy as np
from audit import write,D,H,F,Q,local


def run(src,dest):
    dest.mkdir()
    get=lambda key:pd.read_csv(src/(key+'.csv'))
    r=get('recent').tail(164).copy()
    assert r.t.iloc[-1]-r.t.iloc[0]+Q==41*H and not r.live.any()
    snap=json.loads((src/'snapshot.json').read_text())
    assert get('recent_modes').iloc[0]['end']==local(r.t.iloc[0]-Q) and snap['t']==r.t.iloc[-1]
    assert (r.asof4==r.t.map(lambda t:local(t//(4*H)*(4*H)))).all()
    gates=[]
    for s in [1,-1]:
        ok=lambda x:x*s>0
        tests={'adx':r.adx>25,'stack':ok(r.c4-r.ema20)&ok(r.ema20-r.ema50)&ok(r.ema50-r.ema200),
               'di':r.di==s,'band':r.bb==s,'day':r.day!=-s,'hour':ok(r.close1-r.ema1),
               'spot':ok(r.spot),'perp':ok(r.perp)}
        breakout=(r.close>r.prevHigh if s==1 else r.close<r.prevLow)
        retest=ok(r.close-r.ema1)&(r.low<=r.ema1 if s==1 else r.high>=r.ema1)
        tests['trigger']=ok(r.close-r.open)&(breakout|retest)
        np.testing.assert_array_equal(tests['stack'],r['stack']==s)
        assert not (tests['stack']&tests['adx']).any()
        for name,mask in tests.items():
            gates.append(dict(side=s,test=name,passes=int(mask.sum()),fails=int((~mask).sum()),
                              at0900=bool(mask.iloc[-1])))
    write(dest,'direction',gates)
    calls=get('calls')
    states=get('states')
    gaps=[]
    for row in states.itertuples():
        sub=calls[(calls['sample']==row.sample)&(calls['mode']==row.mode)&(calls.venue=='bn')]
        assert len(sub)==row.entries
        for a,b in zip(sub.itertuples(),list(sub.itertuples())[1:]):
            assert a.close_ms<b.t
            gaps.append(dict(sample=row.sample,mode=row.mode,exit=local(a.close_ms),
                             next_entry=local(b.t),hours=(b.t-a.close_ms)/H))
        assert ((sub.close_ms-sub.t)//Q+(sub.reason=='pending')).sum()==row.active
        assert (~sub.matched).sum()==row.unmatched
        ev=get('events')
        ev=ev[(ev['sample']==row.sample)&(ev['mode']==row.mode)]
        assert len(ev)==row.events and ev.hit.sum()==row.hits
        assert ((ev.event-ev['first'])[ev.hit].between(F,D)).all()
        assert (np.diff(ev.event)>=D).all()
    write(dest,'waits',gaps)
    a=pd.DataFrame(gaps)
    for label in ['reference','history']:
        x=a[(a['sample']==label)&(a['mode']=='original')].hours
        print(label,len(x),sum(x>=41),x.median(),x.max())
    ref=get('summary')
    assert (ref.n==ref.closed+ref.pending).all()
    for row in ref.itertuples():
        z=calls[(calls['sample']==row.sample)&(calls['mode']==row.mode)&(calls.venue==row.venue)]
        if row.side:
            z=z[z.s==row.side]
        assert len(z)==row.n and sum(z.right60)==row.right60
        closed=z[z.reason!='pending']
        np.testing.assert_allclose(closed.net+closed.funding,closed.funded,equal_nan=True,atol=2e-7)
        np.testing.assert_allclose(closed.funded.sum(),row.total,atol=1e-6)
    print('checked',len(calls),'calls and',len(r),'consecutive idle frames')


if __name__=='__main__':
    run(*map(Path,sys.argv[1:]))
