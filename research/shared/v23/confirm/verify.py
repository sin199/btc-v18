"""Recompute touches, filtering, and both entry paths from market data."""
import argparse
from decimal import Decimal
from pathlib import Path
import runpy

from forecast import HERE, ADVANCE, RULES, data, lock, np, pd, STEP
from minutes import validated, cohort
from engine import read_market, SLOT
from core import HISTORY, features, scores

older = runpy.run_path(str(HERE.parent/'foundation/verify.py'))
audit_path = older['audit_path']


def hits(open_time, width, sign, later_sign, delay, side):
    boundary = (600+delay)*1000
    if not side:
        return 'suppressed'
    if delay==90:
        return 'expired'
    if not sign:
        return 'no25'
    if open_time+width<=boundary:
        return 'late'
    if not later_sign:
        return 'no35'
    if sign not in (2,later_sign):
        return 'crossed'
    if open_time<boundary or sign==2:
        return 'unclear'
    return 'eligible'


def first_sides(bars, i, minute):
    price = Decimal(str(bars.close.iat[i]))
    tolerance = Decimal('1e-8')
    top, bottom = price*Decimal('1.0025')-tolerance,price*Decimal('.9975')+tolerance
    b, closing, direction = 0,0,0
    decision = bars.t.iat[i]
    def side(high,low):
        up = Decimal(str(high))>=top
        down = Decimal(str(low))<=bottom
        return 2 if up and down else 1 if up else -1 if down else 0
    for j in range(i+1,i+13):
        c = Decimal(str(bars.close.iat[j]))-price
        if not closing and abs(c)>=price*Decimal('.0035')-tolerance:
            closing = 1 if c>0 else -1
        tag = side(bars.high.iat[j],bars.low.iat[j])
        if not b and tag:
            b, direction = j-i,tag
    start,width = (b-1)*STEP if b else 0,STEP
    if (decision+start) in minute and (b in (3,4) or (b>4 and direction==2)):
        q=minute[decision+start]
        for row in q.itertuples():
            tag = side(row.high,row.low)
            if tag:
                direction,start,width = tag,row.t-decision,60000
                break
        else:
            raise AssertionError('bar touch disagrees')
    return start,width,direction,closing


def run(folder,out):
    ledger=pd.read_csv(folder/'ledger.csv',float_precision='round_trip')
    post=pd.read_csv(HERE/'forecasts/calls.csv',float_precision='round_trip')
    prev=pd.read_csv(HERE/'previous/calls.csv',float_precision='round_trip')
    _, expected=cohort()
    valid,_=validated(HERE/'prices',expected)
    old=pd.read_csv(ADVANCE/'frequency/prices/bars.csv',float_precision='round_trip')
    earlier=dict(tuple(old.groupby(['venue','parent'])))
    verify=[]
    for (year,k),g in ledger.groupby(['year','venue']):
        b = data(year,k)
        x = b.to_numpy()
        m = lock(year,k)
        cuts=m['V23']['cuts']
        a1=m['A1']['cuts']
        decisions=post[(post.year==year)&(post.venue==k)].set_index('i')
        already=prev[(prev.year==year)&(prev.venue==k)].set_index('i')
        minutes={t:frame for (v,t),frame in {**earlier,**valid}.items() if v==k}
        if year==2026:
            market,rates=read_market(k)
            marks=market.set_index('t').mark
        actual={}
        for r in decisions.itertuples():
            assert r.ready
            i=r.Index
            t=b.t.iat[i]
            direction=np.sign(r.V23_up/cuts[0]-r.V23_down/cuts[1])
            gate=max(r.A1_up/a1[0],r.A1_down/a1[1])>=1 and r.A1_up/a1[0]!=r.A1_down/a1[1]
            move=r.first*(b.close.iat[i+1]-b.close.iat[i])/b.close.iat[i]*1e4
            assert abs(move-r.move_bp)<1.e-8
            assert r.wait==r.first and r.refresh==direction and r.same==(r.first if r.first==direction else 0)
            assert r.double==(r.same if gate else 0)
            assert r.price==(r.first if 0<move<=15+1.e-9 else 0)
            assert r.confirm_t==t+STEP
            assert already.at[i,'confirm']==(already.at[i,'previous_side']==r.first)
            actual[i]=first_sides(b,i,minutes)
        for i in decisions.index[::max(1,len(decisions)//12)]:
            # Build the original feature row from exactly the candles known at T-5.
            window=b.iloc[i-1-HISTORY:i].reset_index(drop=True)
            raw=scores(m['V23'],features(window).iloc[[-1]].to_numpy())[0][0]
            predicted=np.sign(raw[0]/cuts[0]-raw[1]/cuts[1])
            assert predicted==already.at[i,'previous_side']
        for r in g.itertuples():
            i,s=r.i,r.side
            side=decisions.at[i,r.rule]
            lag = int(r.rule!='first')
            assert s==side and r.generated==b.t.iat[i]+lag*STEP
            t=r.generated
            lo, width, real, close=actual[i]
            assert (lo,width,real,close)==(r.certainty_start,r.certainty_end-r.certainty_start,r.first25,r.first35)
            for delay in (15,89,90):
                state=hits(lo-lag*STEP,width,real,close,delay,s)
                assert state==getattr(r,'state'+str(delay))
                assert getattr(r,'hit'+str(delay))==(state=='eligible' and s==close)
            if not s:
                assert not r.fill and np.isnan(r.net)
                continue
            # Use the independent legacy path, padding one flat bar after the original
            # expiry when needed. If the final bar was still active, a flat bar cannot
            # newly cross either boundary. Replace its nominal expiry by the real one.
            past = x[i-2:i+13].copy()
            if lag:
                sentinel = past[-1].copy()
                sentinel[0] += STEP
                sentinel[1:4] = sentinel[4]
                past = np.vstack([past,sentinel])
            status,_,trade=audit_path(past,2+lag,s,t)
            assert (r.status,r.fill)==(status,bool(trade))
            assert r.right60==bool(s*(x[i+12,4]-x[i+2+lag,1])>0)
            if not trade:
                assert np.isnan(r.net)
                continue
            entry,end,price,why=trade
            end=min(end,int(b.t.iat[i+12]))
            assert (entry,end,why)==(r.open_px,r.exit_ms,r.exit_kind)
            assert abs(price-r.exit_px)<1.e-8
            change=price/entry-1
            net=s*change*10000.001-7*(2+change)
            stress=s*change*10000.005-15*(2+change)
            assert abs(net-r.net)<1.e-7 and abs(stress-r.stress)<1.e-7
            if year==2026:
                for stamp in range(((t+STEP)//SLOT+1)*SLOT,end+1,SLOT):
                    rate=rates.loc[stamp]
                    mark=rate.mark if np.isfinite(rate.mark) else marks.loc[stamp]
                    cash=-s*rate.rate*mark*1e4/entry
                    net+=cash
                    stress+=cash
                assert abs(net-r.funded)<1.e-7 and abs(stress-r.stress_funded)<1.e-7
        assert len(g)==len(RULES)*len(decisions)
        verify.append(dict(year=year,venue=k,anchors=len(decisions),checked_paths=len(g)))
    pd.DataFrame(verify).to_csv(out,index=False,mode='x')
    print(sum(r['checked_paths'] for r in verify),'paths verified')

if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('folder',type=Path)
    p.add_argument('out',type=Path)
    args=p.parse_args()
    run(args.folder,args.out)
