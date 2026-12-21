"""Independent scalar checks, synthetic boundaries and frozen prediction parity."""
from pathlib import Path
import sys
import numpy as np
import pandas as pd
from core import (STEP,D,H,TRAIN,CAL,END,START,HERE,SYMBOL,archive,features,select,EPS)
from predict import latest,check_open,load
from labels import outcomes
sys.path.insert(0,str(HERE.parent))
from engine import read_market, funding_cache

if not __debug__:
    raise RuntimeError('assertions required')


def boundary():
    t=START+np.arange(1,21)*STEP
    x=pd.DataFrame(dict(t=t,open=100.,high=100.01,low=99.99,close=100.,volume=1.))
    for s in (1,-1):
        i=3
        b=x.copy()
        good,bad=('high','low') if s==1 else ('low','high')
        b.loc[i+3,['close',good]]=100+s*.35
        a=outcomes(b)
        assert a['direction'][i]==s and a['step'][i]==3
        b.loc[i+2,[good,'close']]=100+s*.35
        assert outcomes(b)['direction'][i]==0
        b.loc[i+2,good]=100+s*.45
        b.loc[i+2,bad]=100-s*.15
        assert outcomes(b)[s]['reason'][i]=='stop'
        b.loc[i+1,bad]=100-s*.15
        assert outcomes(b)[s]['why'][i]=='wait_stop'
        b=x.copy()
        b.loc[i+2,'open']=100-s*.15
        b.loc[i+2,bad]=100-s*.15
        assert outcomes(b)[s]['why'][i]=='open_stop'
        b=x.copy()
        b.loc[i+3,['open',good]]=100+s*.46
        b.loc[i+3,bad]=100-s*.4
        assert outcomes(b)[s]['reason'][i]=='open_target'
        b=x.copy()
        b.loc[i+12,['close',good]]=100+s*.45
        assert outcomes(b)[s]['win'][i] and outcomes(b)['direction'][i]==s
        b=x.copy()
        b.loc[i+13,['close',good]]=100+s*.45
        assert not outcomes(b)[s]['win'][i] and outcomes(b)['direction'][i]==0
    inp=np.tile([1.,0.],(40,1))
    inp[0]=[1.,1.]
    sent,_=select(inp,[1,1],START+np.arange(D-7,D+33)*STEP)
    assert np.array_equal(np.flatnonzero(sent),[1,7,13,19,25])


def check_all(venue,rows):
    m=load(venue)
    assert m['last_fit_T']+H*STEP==START+TRAIN*STEP
    assert m['last_selection_T']+H*STEP==START+CAL*STEP
    b=archive(venue,END)
    original,rates=read_market(venue)
    funding=funding_cache(original,rates)
    tape=b.values
    for _,frame in rows.groupby('method'):
        assert frame.groupby('utc_day').size().max()<=3
        assert frame.i.diff().min()>=6
    for r in rows.itertuples():
        i,s,c=r.i,r.side,r.reference
        assert CAL<=i<END-H and tape[i,0]==r.t and c==tape[i,4]
        assert r.entry_t==r.t+STEP and r.expiry==r.t+12*STEP
        def first(n):
            for j in range(1,13):
                delta=tape[i+j,4]-c
                if abs(delta)>=n*c/1e4-EPS:
                    return j,int(np.sign(delta))
            return 0,0
        j,side=first(35)
        assert r.first35_bar==j and r.first35_side==side and r.early==(j>=3 and s==side)
        assert not r.early or r.lead_min==5*j
        window=tape[i-2:i+1]
        dist=(c-min(window[:,3])) if s>0 else (max(window[:,2])-c)
        stop=c-s*max(c*.0015,min(c*.0045,dist))
        assert abs(stop-r.stop)<EPS
        adverse=3 if s>0 else 2
        px=tape[i+2,1]
        allow=(s*(tape[i+1,adverse]-stop)>EPS and abs(px-c)<=.0015*c+EPS and s*(px-stop)>EPS)
        assert r.filled==allow and r.joint==(r.early and r.target_first)
        if not allow:
            assert not r.target_first and pd.isna(r.bracket)
            continue
        assert px==r.entry
        goal=px+s*.0045*px
        for h in range(2,13):
            stamp,o,high,low,close,_=tape[i+h]
            if not min(stop,goal)+EPS<o<max(stop,goal)-EPS:
                end,exit_px=stamp-STEP,o
                break
            if (low<=stop+EPS if s>0 else high>=stop-EPS):
                end,exit_px=stamp,stop
                break
            if (high>=goal-EPS if s>0 else low<=goal+EPS):
                end,exit_px=stamp,goal
                break
        else:
            end,exit_px=tape[i+12,0],tape[i+12,4]
        assert r.exit_t==end and abs(r.exit_price-exit_px)<EPS
        assert r.target_first==(s*(exit_px-goal)>=-EPS)
        def net(t,final,fee=5,slip=2):
            ratio=final/px
            cost=slip*(1+ratio)+fee*(1+ratio+s*(1-ratio)*slip/1e4)
            due=(r.entry_t//(96*STEP)+1)*96*STEP
            return s*1e4*(ratio-1)-cost-(s*1e4*funding[due]/px if due<=t else 0.)
        assert abs(net(end,exit_px)-r.bracket)<EPS
        assert abs(net(end,exit_px,10,5)-r.stress)<EPS
        for h in (6,9,12):
            path=[net(tape[i+j,0],tape[i+j,4]) for j in range(2,h+1)]
            for name,v in [('net',path[-1]),('best',max(path)),('worst',min(path))]:
                assert abs(getattr(r,name+str(5*h))-v)<EPS
    # Exact prefix and streaming inference, including the first accepted call each side.
    b['venue']=venue
    full=features(b)
    selected=rows[rows.method=='V23']
    for r in pd.concat([selected.groupby('side').head(2),selected.tail(2)]).itertuples():
        start=max(0,(r.i//D-7)*D)
        piece=b.iloc[start:r.i+1].reset_index(drop=True)
        np.testing.assert_array_equal(features(piece).values[-1],full.values[r.i])
        signal=latest(venue,piece,r.t+15000)
        assert signal['side']==r.side
        z=signal['scores']['long' if r.side>0 else 'short']
        assert abs(z['joint']-r.score)<1e-12
        assert check_open(signal,venue,b.iloc[r.i+1],b.open.iat[r.i+2],r.entry_t)==r.status
    for bad,now in [(piece,r.t-1),(piece,r.t+STEP),(piece.drop(index=5).reset_index(drop=True),r.t),
                    (piece.assign(venue='wrong'),r.t)]:
        try:
            latest(venue,bad,now)
        except ValueError:
            pass
        else:
            raise AssertionError('accepted invalid inference')
    print(venue,len(rows),'calls, eligibility, lead, quota, OHLC order, cash flows and inference OK')


if __name__=='__main__':
    boundary()
    folder=Path(sys.argv[1]) if len(sys.argv)>1 else HERE/'results'
    df=pd.read_csv(folder/'calls.csv',float_precision='round_trip')
    for venue in SYMBOL:
        check_all(venue,df[df.venue==venue])
