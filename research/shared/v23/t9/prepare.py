"""Rebuild T9 from raw closed bars, using the frozen G2 issues before scoring."""
from pathlib import Path
import argparse
import json
import subprocess
import sys

HERE=Path(__file__).resolve().parent
FLOW=HERE.parent/'d8'/'flow'
sys.path.insert(0,str(HERE.parent/'d8'))
from predict import archive,END,D,STEP,base_votes,fit_base,pd,np,validate
from core import COLS
HORIZONS=(30,45,60)
INTERVALS=('90d','recent','extra')
LENS={'90d':25896,'recent':4169,'extra':131}
KEYS=['period','venue','t','h']


def load(venue,period):
    if period=='prior':
        x=pd.read_csv(HERE.parents[1]/'w11-expansion'/'inputs'/'earlier.csv.gz',float_precision='round_trip')
        b=x.loc[x.venue==venue,['t','o','h','l','c','v']].reset_index(drop=True)
        b.columns=COLS
        b['t']+=STEP
        assert len(b)==END and b.t.iat[0]==1734307200000+STEP
        assert b.volume.eq(0).sum()==(3 if venue=='bn' else 0)
    elif period in ('90d','year'):
        b=archive(venue,END)
    elif period=='recent':
        b=pd.read_csv(FLOW/'inputs'/f'{venue}.csv.gz',float_precision='round_trip')[COLS]
        validate(b)
    elif period=='extra':
        b=pd.read_csv(HERE/'snapshot'/f'{venue}-5m.csv.gz',float_precision='round_trip')
        validate(b)
        np.testing.assert_allclose(b.iloc[:D],load(venue,'recent').iloc[-D:],rtol=0,atol=1e-9)
    else:
        raise ValueError(period)
    assert (b.t.diff().dropna()==STEP).all()
    return b


def mask(venue,period,b,old):
    if period=='extra':
        # 24h warmup and then one hour after D8's last possible outcome.
        g2=base_votes(venue,b.iloc[:-13],fit_base(venue,END))[0]
        times=b.t.iloc[D+12:-13].to_numpy()
        assert times[0]==int(pd.Timestamp('2026-12-31T13:35Z').timestamp()*1000)
        assert times[-1]==int(pd.Timestamp('2027-01-01T00:25Z').timestamp()*1000)
        return pd.DataFrame(g2[12:],index=times,columns=HORIZONS)
    if period in ('90d','recent'):
        x=old[(old.period==period)&(old.venue==venue)]
        return x.pivot(index='t',columns='h',values='g2')
    return None


def scan(venue,b,votes):
    # Annual checks use only first confirmation per state. They have no G2 comparator.
    if votes is None:
        start,stop=0,len(b)
    else:
        assert tuple(votes.columns)==HORIZONS
        left=int(b.t.searchsorted(votes.index[0]))
        start,stop=left-D,left+len(votes)
        assert start>=0 and stop<=len(b)
        np.testing.assert_array_equal(b.t.iloc[left:stop],votes.index)
    tape=b.iloc[start:stop].reset_index(drop=True)
    rows=tape[['t','high','low','close','volume']].values.tolist()
    if votes is not None:
        for r,vs in zip(rows[D:],votes.to_numpy().tolist(),strict=True):
            r.extend(vs)
    raw=json.dumps(dict(venue=venue,rows=rows),allow_nan=False)
    out=subprocess.check_output(['node',str(HERE/'replay.mjs')],input=raw,text=True)
    result=json.loads(out)
    return tape,result


def lock(out):
    old=pd.read_csv(FLOW/'votes.csv.gz',usecols=[*KEYS,'g2'])
    records,events=[],[]
    for venue in ('bn','okx'):
        for period in (*INTERVALS,'prior','year'):
            b=load(venue,period)
            votes=mask(venue,period,b,old)
            tape,result=scan(venue,b,votes)
            events.extend(dict(period=period,**event) for event in result['events'])
            if votes is None:
                continue
            a=np.asarray(result['locked'],dtype=np.int64)
            assert a.shape==(LENS[period],12)
            np.testing.assert_array_equal(a[:,0],votes.index)
            np.testing.assert_array_equal(a[:,3::3],votes)
            for j,h in enumerate(HORIZONS):
                t,started,state=a[:,:3].T
                g2,t9,w=a[:,3+3*j:6+3*j].T
                assert np.array_equal(abs(t9),abs(g2))
                assert np.array_equal(w,np.where(g2!=t9,0,g2))
                assert np.all((state==0)|((started<=t)&(t<started+12*STEP)))
                frame=pd.DataFrame(dict(period=period,venue=venue,t=t,h=h,started=started,
                                        state=state,g2=g2,t9=t9,w=w))
                records.append(frame)
    locked=pd.concat(records,ignore_index=True)
    assert len(locked)==sum(LENS.values())*6 and not locked.duplicated(KEYS).any()
    out.mkdir(exist_ok=True,parents=True)
    for key,frame in [('locked',locked),('events',pd.DataFrame(events))]:
        frame.to_csv(out/(key+'.csv.gz'),index=False,compression={'method':'gzip','mtime':0})
        print(key,len(frame))


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('out',type=Path)
    lock(p.parse_args().out)
