"""Continue the frozen schedule and gate for the newly closed UTC day."""
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent
EXT = HERE.parent/'receipt-extension'
sys.path.insert(0,str(EXT))
import extend as prior
from extend import (read, np, pd, VENUES, STEP, D, H, MINUTE, SLOT, KEY,
                    GZIP, ticks_exact, inputs)
from fetch_day import BEGIN, END

FIRST = prior.OLD_N+6*D


def pin(*stages):
    prior.pin('ACTIONS','RESULTS','AUDIT')
    for name in ('INPUTS','DATA',*stages):
        subprocess.run(['sha256sum','--quiet','-c',name+'.sha256'],cwd=HERE,check=True)


def markets(venue):
    b,ticks,_,_=prior.tape(venue)
    z=read(HERE/f'data/{venue}-1m.csv.gz')
    f=read(HERE/f'data/{venue}-5m.csv.gz')
    assert len(b)==FIRST and b.t.iat[-1]==BEGIN
    q=ticks_exact(z)
    x=q.reshape(-1,5,4)
    rebuilt=np.column_stack([x[:,0,0],x[:,:,1].max(1),x[:,:,2].min(1),x[:,-1,3]])
    np.testing.assert_array_equal(rebuilt,ticks_exact(f))
    np.testing.assert_allclose(z.volume.values.reshape(-1,5).sum(1),f.volume,atol=1e-6,rtol=0)
    assert z.volume.gt(0).all()
    f['t']+=STEP
    full=pd.concat([b,f],ignore_index=True)
    assert full.t.iat[-1]==END and full.t.diff().dropna().eq(STEP).all()
    return full,np.vstack([ticks,q])


def ledger(venue,b,ticks,f):
    q=f.copy().reset_index(drop=True)
    q['complete']=q.j.ge(FIRST)&q.j.lt(len(b)-H)
    assert q.complete.all()
    q['test']=True
    q['exit_ms']=q.t+60*MINUTE
    q['ref']=ticks[(q.j.values+1)*5-1,3]
    q['end']=ticks[(q.j.values+1)*5+59,3]
    funding=read(HERE/'data/funding.csv').query('venue == @venue').set_index('stamp')
    mark=funding.mark.fillna(b.set_index('t').close.reindex(funding.index))
    assert mark.gt(0).all()
    cash=(funding.rate*mark).to_dict()
    for lag in (1,2,3):
        entry=ticks[(q.j.values+1)*5+lag,0]
        q[f'open{lag}']=entry
        scaled=(entry-q.ref)*q.dual*10000
        q[f'drift{lag}']=scaled/q.ref
        q[f'bucket{lag}']=np.where(scaled>5*q.ref,'chase',np.where(scaled< -5*q.ref,'adverse','near'))
        q[f'gross{lag}']=(q.end-entry)*10000/entry
        exposed=np.array([sum(cash[u] for u in range((t//SLOT+1)*SLOT,e+1,SLOT))
                          for t,e in zip(q.t+lag*MINUTE,q.exit_ms,strict=True)])
        q[f'fund{lag}']=exposed*1e8/entry
        for fee,name in [(7,'fee'),(15,'cost')]:
            q[f'{name}{lag}']=fee*(1+q.end/entry)
        q[f'net{lag}']=q.dual*(q[f'gross{lag}']-q[f'fund{lag}'])-q[f'fee{lag}']
    return q


def decisions(out):
    pin()
    frames,actions=[],[]
    earlier=read(EXT/'results/issues.csv.gz')
    committed=read(EXT/'forecasts/actions.csv')
    for venue in VENUES:
        b,ticks=markets(venue)
        c=prior.forecast(venue,b,inputs(b))
        old=committed[committed.venue==venue].reset_index(drop=True)
        frozen=c[c.j.lt(FIRST-H)&c.state.eq('sent')]
        assert not c[c.j.between(FIRST-H,FIRST-1)].state.eq('sent').any()
        np.testing.assert_array_equal(old[KEY],frozen[KEY])
        new=c[c.j>=FIRST]
        f=ledger(venue,b,ticks,new[new.state=='sent'])
        history=earlier[earlier.venue==venue]
        a=prior.gate(venue,pd.concat([history,f],ignore_index=True))
        pd.testing.assert_frame_equal(a[a.j<FIRST].reset_index(drop=True),old)
        action=a[a.j>=FIRST]
        frames.append(new)
        actions.append(action)
        print(venue,len(new),len(action),'new sends',flush=True)
    out.mkdir(parents=True,exist_ok=False)
    pd.concat(frames,ignore_index=True).to_csv(out/'candidates.csv',index=False)
    pd.concat(actions,ignore_index=True).to_csv(out/'actions.csv',index=False)


if __name__=='__main__':
    decisions(Path(sys.argv[1]))
