"""Evaluate the locked candidate once. Never tune or refit on this period."""
import json
from pathlib import Path
import subprocess
import sys
import numpy as np
import pandas as pd

from signals import HERE, BASE, VERS, D, START, ORIGIN, STEP, SLOT, inputs, context, build
from execution import execute, metrics, price
from screen import csv, window, replay


def daily(p, selected, reference):
    d = pd.DataFrame(index=np.arange(60,90))
    for k, take in [('candidate',selected),('base',reference)]:
        d[k] = p.net.where(take,0).groupby(p.day).sum().reindex(d.index,fill_value=0)/10
    d['difference'] = d.candidate-d.base
    d['date_utc'] = pd.to_datetime(ORIGIN+(START+d.index*D)*STEP,unit='ms').strftime('%Y-%m-%d')
    rng = np.random.default_rng(15021)
    starts = rng.integers(30,size=(10000,10))
    ids = (starts[:,:,None]+np.arange(3))%30
    ci = []
    for name in ('candidate','difference'):
        y = d[name].to_numpy()
        estimates = y[ids].mean(axis=(1,2))
        lo,hi = np.quantile(estimates,[.0125,.9875])
        ci.append(dict(portfolio=name,mean=y.mean(),lower=lo,upper=hi))
    return d,ci


def reconcile(raw, risk, tape, settlement):
    original = {r['t']:r for r in json.loads((HERE.parent/'v21-board/public/compare.json').read_text())
                if r['version']=='V15'}
    stats = []
    for mode in ('m30','m60'):
        p = price(raw,tape,settlement,risk,mode)
        assert len(p)==len(original)==993
        for r in p.itertuples():
            a = original[r.t]
            assert a['side']==r.side and a['entry']==r.entry
            for col in ('gross','funding','net','exit'):
                assert abs(a[mode][col]-getattr(r,col))<1e-7
        for limits in [False,True]:
            ok = np.ones(len(p),bool)
            take = execute(p,ok) if limits else ok
            stats.append(dict(mode=mode,single_position=limits,**metrics(p,take,ok)))
    return stats


def details(p, allow, take, x, flags):
    frame = p.copy()
    frame.insert(4,'bj',pd.to_datetime(frame.t,unit='ms').add(pd.Timedelta(hours=8)).dt.strftime('%Y-%m-%d %H:%M'))
    frame['status'] = np.select([take,allow],['trade','occupied'],default='skip')
    # The ridge feature is log(volume ratio). Report the actual multiple in the ledger.
    frame['volume_ratio'] = np.exp(x.volume.to_numpy())
    frame['signed_flow'] = x.flow.to_numpy()
    frame['atr_pct'] = x.atr.to_numpy()*100
    frame['v21_short_active'] = x.short21.to_numpy()
    frame['stop'] = frame.entry*(1-frame.side*frame.risk)
    frame['target'] = frame.entry*(1+frame.side*2*frame.risk)
    return pd.concat([frame,flags.add_prefix('signal_')],axis=1)


def main(out):
    subprocess.run(['sha256sum','--quiet','-c','LOCK.sha256'],cwd=HERE,check=True)
    lock = json.loads((HERE/'freeze/lock.json').read_text())
    mode,rule = lock['mode'],lock['rule']
    assert (mode,rule)==('bracket','flow_volume')
    out.mkdir(parents=True,exist_ok=False)
    tests = {'selection':lock['passed']}
    diagnostics, scoring, blocks, counts = [],[],[],[]
    for key in ['bn','refit','okx']:
        raw,bn,tape,funding,settle = inputs(90,key)
        # Do not request V21 decisions past the last V15 trigger (including the terminal boundary).
        values = build(raw,context(bn[:raw.i.max()+1],funding))
        assert list(values[1].columns)==lock['inputs']
        events, data = window(raw,values,60,90)
        rules,features,risk = data
        counts.append(dict(source=key,raw=len(raw),before=(raw.i<START+60*D).sum(),
                           holdout=len(events),trimmed=(raw.i+1+48>len(tape)).sum()))
        allow = rules[rule]
        for md,name,p,a,taken,predicted in replay(events,data,tape,settle,lock['models']['60']):
            diagnostics.append(dict(source=key,mode=md,rule=name,**metrics(p,taken,a)))
        p = price(events,tape,settle,risk,mode)
        take = execute(p,allow)
        ref = execute(p,np.ones(len(p),bool))
        late = price(events,tape,settle,risk,mode,delay=2)
        alt = execute(late,allow)
        score = metrics(p,take,allow)
        for name,book,traded,flags in [('selected',p,take,allow),('delayed',late,alt,allow),
                                      ('unfiltered',p,ref,np.ones(len(p),bool))]:
            scoring.append(dict(source=key,case=name,**metrics(book,traded,flags)))
        csv(details(p,allow,take,features,rules),out/f'{key}-signals.csv')
        if key!='bn':
            tests[key+'_count'] = score['n']>=10
            tests[key+'_positive'] = score['total']>0
            continue
        day,ci = daily(p,take,ref)
        csv(day,out/'daily.csv')
        csv(ci,out/'intervals.csv')
        tests.update(count=score['n']>=30, first=day.candidate.iloc[:15].sum()>0,
                     second=day.candidate.iloc[15:].sum()>0,
                     without_best=day.candidate.sum()-day.candidate.max()>0,
                     net_lower=ci[0]['lower']>0,increment_lower=ci[1]['lower']>0,
                     stress=score['stress']>0,delay=late.net[alt].sum()>0)
        csv(reconcile(raw,values[2],tape,settle),out/'baseline.csv')
        for label,lo,hi in [('fit',0,30),('fold_1',30,45),('fold_2',45,60),
                            ('test',60,90),('full',0,90)]:
            ev,(fl,ft,rs) = window(raw,values,lo,hi)
            book = price(ev,tape,settle,rs,mode)
            accepted = execute(book,fl[rule])
            if label=='full':
                csv(details(book,fl[rule],accepted,ft,fl),out/'full-signals.csv')
            for s in [0,1,-1]:
                mask = np.ones(len(ev),bool) if not s else ev.side==s
                # Attribute taken trades by direction without reopening other positions.
                blocks.append(dict(period=label,side=s,**metrics(book[mask],accepted[mask],fl[rule][mask])))
        diagnostic = pd.DataFrame([r for r in diagnostics if r['source']=='bn'])
        verify = diagnostic[(diagnostic['mode']==mode)&(diagnostic.rule==rule)].iloc[0]
        assert verify.n==score['n'] and abs(verify.total-score['total'])<1e-9
        print('Holdout',score)
        print('Daily intervals',ci)
    csv(scoring,out/'verdict.csv')
    csv(diagnostics,out/'diagnostics.csv')
    csv(blocks,out/'periods.csv')
    csv(counts,out/'coverage.csv')
    csv([dict(condition=k,passed=bool(v)) for k,v in tests.items()],out/'checks.csv')
    print('Passed',sum(tests.values()),'of',len(tests),'conditions')
    print('Observe only' if all(tests.values()) else 'Reject. No fallback selection.')


if __name__=='__main__':
    main(Path(sys.argv[1]))
