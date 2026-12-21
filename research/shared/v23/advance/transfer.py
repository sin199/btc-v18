"""Reuse unchanged A1 code with the 2024 exchange archive and an isolated output root."""
import argparse
from contextlib import contextmanager
import json
from pathlib import Path
import subprocess
import model
from model import ROOT, END, CAL, STEP, SYMBOL, np, pd, digest, save
import judge
import evidence
import recover
from history import START

PRIOR = ROOT/'prior'


def tape(year,venue,n):
    assert year==2024 and venue in SYMBOL
    frame = pd.read_csv(PRIOR/'market.csv.gz', skiprows=range(1, END+1) if venue=='okx' else None,
                        nrows=n, float_precision='round_trip')
    assert len(frame)==n and frame.venue.eq(venue).all()
    b = frame[list('tohlcv')].copy()
    b.columns = model.COLS
    np.testing.assert_array_equal(b.t, START+np.arange(n)*STEP)
    b['t'] += STEP
    return b


def check(manifest):
    subprocess.run(['sha256sum','--quiet','-c',manifest], cwd=ROOT, check=True)


def prior_calls():
    check('PRIOR_LOCK.sha256')
    return evidence.read(PRIOR/'forecasts/calls.csv')


@contextmanager
def inputs():
    # Bind only external data providers in this process. Restore even on failure.
    overrides = [(module, 'market', tape) for module in [model, evidence, judge]]
    overrides += [(module, 'calls', prior_calls) for module in [evidence, recover]]
    overrides += [(recover,'ROOT',PRIOR),(judge,'ROOT',PRIOR)]
    previous = [(obj,name,getattr(obj,name)) for obj,name,_ in overrides]
    try:
        for obj,name,value in overrides:
            setattr(obj,name,value)
        yield
    finally:
        for obj,name,value in previous:
            setattr(obj,name,value)


def predict_with_gaps(rec,b):
    # Only use T and its past to pause. Zero scores never take an alert slot.
    x = model.inputs(b)
    a = model.clocks(b,x)
    ix = np.arange(CAL,END-model.H)
    ready = x.loc[ix].notna().all(axis=1).to_numpy()
    data = pd.DataFrame(dict(i=ix,t=b.t.values[ix],year=2024,venue=rec['venue']))
    for name,frame in [('V23',x),('A1',a)]:
        m = rec[name]
        raw = np.zeros((len(ix),2))
        raw[ready] = model.rate(m,frame.loc[ix[ready]])
        strength = raw/m['cuts']
        data[name+'_up'],data[name+'_down'] = raw.T
        data[name] = np.sign(strength[:,0]-strength[:,1]).astype(int)
        data[name+'_sent'] = model.select(raw,m['cuts'],data.t.values)[0]
    data['hour'] = np.sign(b.close.diff(12).values[ix]).astype(int)
    data['long'],data['short'] = 1,-1
    issued = data[data.V23_sent.ne(0)|data.A1_sent.ne(0)].reset_index(drop=True)
    print(rec['venue'],'unavailable features',sum(~ready))
    return issued


def run(action, out):
    model.guard()
    check('FROZEN.sha256')
    check('PRIOR.sha256')
    if action=='fit':
        lock = out/'locked'
        lock.mkdir(parents=True, exist_ok=False)
        for k in SYMBOL:
            model.fit(2024, k, lock)
        save(lock/'lock.json',{p.name:digest(p) for p in sorted(lock.glob('*.json'))})
        forecast = out/'forecasts'
        forecast.mkdir(exist_ok=False)
        df = []
        for k in SYMBOL:
            rec = json.loads((lock/f'{k}2024.json').read_text())
            assert rec['cal_last']+12*STEP < rec['test_start']
            b = tape(2024,k,END)
            issued = predict_with_gaps(rec,b)
            if b.volume.min()>0:
                pd.testing.assert_frame_equal(issued,model.forecast(rec,b))
            df.append(issued)
        pd.concat(df,ignore_index=True).to_csv(forecast/'calls.csv',index=False)
    elif action=='minutes':
        evidence.get(out/'prices')
    elif action=='recover':
        recover.run(out/'complete')
    else:
        subprocess.run(['sha256sum','--quiet','-c','PRICES.sha256'],cwd=PRIOR,check=True)
        df = prior_calls()
        clean, windows = evidence.validated(PRIOR/'complete',evidence.boundaries(df))
        ledger,pools = judge.evaluate(df,clean)
        coverage = []
        for k in SYMBOL:
            b = tape(2024,k,END)
            good = b.volume.gt(0)
            history = good.rolling(model.HISTORY+1).min().eq(1)
            settlement = good.rolling(model.H+1).min().shift(-model.H).eq(1)
            ix = np.arange(CAL,END-model.H)
            valid = (history & settlement).values
            issued = df[df.venue==k].i.values
            # Stop rather than silently discard an issued call with no settlement.
            assert valid[issued].all(), issued[~valid[issued]]
            coverage.append(dict(venue=k,windows=len(ix),no_history=sum(~history.values[ix]),
                gap_ahead=sum(history.values[ix]&~settlement.values[ix]),valid=sum(valid[ix])))
            y = model.outcomes(b)
            step,side = model.first_touch(b)
            for s in (1,-1):
                valid_side = (step[ix]>=4)&(side[ix]==s)&(y['first'][ix]==s)
                pools.loc[(pools.venue==k)&(pools.side==s),'possible'] = sum(valid[ix]&valid_side)
        target = out/'results'
        target.mkdir(parents=True,exist_ok=False)
        for name,frame in [('ledger',ledger),('windows',windows),('pools',pools),
                ('coverage',pd.DataFrame(coverage)),('summary',judge.summary(ledger,pools)),
                ('intervals',judge.intervals(ledger))]:
            frame.to_csv(target/f'{name}.csv',index=False)


if __name__=='__main__':
    p = argparse.ArgumentParser()
    p.add_argument('action',choices=['fit','minutes','recover','score'])
    p.add_argument('out',type=Path)
    args = p.parse_args()
    with inputs():
        run(args.action,args.out)
