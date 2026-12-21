"""Evaluate both issuance times against the same first move and expiry."""
import argparse
from pathlib import Path
import subprocess

from forecast import HERE, RULES, anchors, data, np, pd, STEP, verify_inputs
from minutes import cohort, validated, MINUTE
from judge import assess, funding_cache, read_market, fees_with_funding, amount, FEES, STRESS
from core import EPS

LATENCIES = (15, 89, 90)


def costs(bars, decision, expiry, side, funding):
    ref = bars.close.iat[decision]
    low = bars.low.iloc[decision-2:decision+1].min()
    high = bars.high.iloc[decision-2:decision+1].max()
    past_edge = low if side==1 else high
    distance = np.clip(side*(ref-past_edge), ref*.0015, ref*.0045)
    stop = ref - side*distance
    entry_bar = decision+2
    wait = bars.iloc[decision+1]
    entry = bars.open.iat[entry_bar]
    invalid = (wait.low if side==1 else wait.high)
    if side*(invalid-stop)<=EPS:
        return dict(fill=False, status='wait_stop')
    if side*(entry-stop)<=EPS:
        return dict(fill=False, status='open_stop')
    if abs(entry-ref)>ref*.0015+EPS:
        return dict(fill=False, status='deviation')
    target = entry*(1+side*.0045)
    end = bars.t.iat[expiry]
    price = bars.close.iat[expiry]
    status = 'expiry'
    for k in range(entry_bar,expiry+1):
        r = bars.iloc[k]
        adverse,favorable = (r.low,r.high) if side==1 else (r.high,r.low)
        if side*(r.open-stop)<=EPS:
            end,price,status = r.t-STEP,r.open,'open_stop'
        elif side*(r.open-target)>=-EPS:
            end,price,status = r.t-STEP,r.open,'open_target'
        elif side*(adverse-stop)<=EPS:
            end,price,status = r.t,stop,'stop'
        elif side*(favorable-target)>=-EPS:
            end,price,status = r.t,target,'target'
        else:
            continue
        break
    fills = [(int(end),price,1.,'exit')]
    opened = int(bars.t.iat[decision])+STEP
    out = dict(fill=True,status='filled',exit_kind=status,open_px=entry,exit_px=price,exit_ms=int(end),target='target' in status,
               net=amount(entry,price,side,*FEES),stress=amount(entry,price,side,*STRESS))
    if funding is not None:
        for label, spec in [('funded',FEES),('stress_funded',STRESS)]:
            out[label] = fees_with_funding(entry,fills,side,opened,funding,spec)[0]
    return out


def move(r, proof):
    lower, width, side = int(r.lower_ms),int(r.width_ms),int(r.side25)
    if r.first25==4:
        bars = proof[r.venue,r.t+3*STEP]
        for z in bars.itertuples():
            up = z.high >= r.reference*1.0025-EPS
            down = z.low <= r.reference*.9975+EPS
            if up or down:
                return z.t-r.t, MINUTE, (2 if up and down else 1 if up else -1)
        raise ValueError('five-minute touch not reproduced')
    return lower, width, side


def records(df, proof):
    previous = anchors()
    keys = ['year','venue','i','t']
    old_by_key = {tuple(getattr(r,k) for k in keys):r for r in previous.itertuples()}
    rows = []
    for (year,venue),group in df.groupby(['year','venue']):
        bars = data(year,venue)
        funding = funding_cache(*read_market(venue)) if year==2026 else None
        for r in group.itertuples():
            ref = old_by_key[year,venue,r.i,r.t]
            assert ref.side==r.first and ref.valid
            lower,width,actual_first = move(ref,proof)
            for policy in RULES:
                lag = 0 if policy=='first' else 1
                side = getattr(r,policy)
                shift = lag*STEP
                base = dict(year=year,venue=venue,i=r.i,t=r.t,rule=policy,side=side,day=r.i//288,
                            generated=r.t+shift,certainty_start=lower,certainty_end=lower+width,
                            first25=actual_first,first35=ref.side35,cluster=ref.cluster,
                            endpoint=ref.endpoint,prediction_changed=bool(side and side!=r.first))
                for delay in LATENCIES:
                    state = assess(ref.first25,actual_first,ref.side35,lower-shift,width,delay)
                    if not side:
                        state = 'suppressed'
                    base['state'+str(delay)]=state
                    base['hit'+str(delay)]=state=='eligible' and side==ref.side35
                base['remaining_floor_s'] = (lower-shift)/1000-15 if ref.first25 else None
                if policy=='first':
                    assert base['hit15']==ref.hit15 and base['hit89']==ref.hit89
                if side:
                    decision,expiry = r.i+lag,r.i+12
                    px = bars.open.iat[decision+2]
                    outcome = side*(bars.close.iat[expiry]-px)
                    base['right60'] = outcome>0
                    base.update(costs(bars,decision,expiry,side,funding))
                    if policy=='first':
                        assert base['fill']==ref.fill and base['right60']==ref.right60
                        if ref.fill:
                            assert abs(base['net']-ref.net)<1.e-8 and base['exit_kind']==ref.exit_kind
                else:
                    base.update(right60=False,fill=False,status='suppressed')
                rows.append(base)
    return pd.DataFrame(rows)


def summary(ledger):
    rows=[]
    for (year,venue),g in ledger.groupby(['year','venue']):
        first = g[g.rule=='first'].set_index('i')
        wait = g[g.rule=='wait'].set_index('i')
        for policy in RULES:
            current = g[g.rule==policy].set_index('i')
            for s in (0,1,-1):
                q = current if not s else current[current.side==s]
                anchors = first if not s else first[first.side==s]
                old_hits = set(anchors[anchors.hit15].cluster)
                original = anchors.hit15.reindex(q.index,fill_value=False)
                delayed = wait.hit15.reindex(q.index)
                on = q.side.ne(0)
                known = q.state15.eq('eligible').sum()
                hit = q.hit15.sum()
                touched = set(q[q.hit15].cluster)
                assert 0 not in touched
                row = dict(year=year,venue=venue,rule=policy,side=s,initial=len(anchors),
                    n=on.sum(),hit=hit,hit89=q.hit89.sum(),hit90=q.hit90.sum(),
                    sign_correct_if_eligible=hit/known if known else None,eligible=known,
                    uncertain=q.state15.eq('unclear').sum(),right60=q.right60.sum(),
                    hit_per_issued=hit/on.sum() if on.any() else None,
                    hit_per_initial=hit/len(anchors),waves=len(touched),
                    waves_old=len(old_hits),waves_lost=len(old_hits-touched),waves_added=len(touched-old_hits),
                    original_hits_lost=(~q.hit15 & original).sum(),
                    original_hits_suppressed=int((anchors.hit15 & ~anchors.index.isin(q[on].index)).sum()),
                    fixed_vs_wait=(q.hit15 & ~delayed).sum(),broken_vs_wait=(~q.hit15 & delayed).sum(),
                    lead_floor_median_s=q[q.hit15].remaining_floor_s.median(),
                    fills=q.fill.sum(),joint=(q.hit15 & q.target.eq(True)).sum(),
                    net=q.net.mean(),stress=q.stress.mean(),funded=q.funded.mean(),
                    stress_funded=q.stress_funded.mean(),net_per_initial=q.net.fillna(0).sum()/len(anchors))
                rows.append(row)
    return pd.DataFrame(rows)


def intervals(ledger):
    rng = np.random.default_rng(2311)
    starts = rng.integers(0,90,(10000,13))
    indices = ((starts[:,:,None]+np.arange(7))%90).reshape(10000,-1)[:,:90]
    rows=[]
    for (year,venue),g in ledger.groupby(['year','venue']):
        def totals(name):
            q = g[g.rule==name].copy()
            q['n'] = q.side.ne(0)
            q['initial'] = True
            q['eligible'] = q.state15.eq('eligible')
            days = q.groupby('day')[['hit15','n','initial','eligible']].sum().reindex(range(275,365),fill_value=0)
            return np.vstack([days.sum().values, days.values[indices].sum(axis=1)])
        same = totals('same')
        for control in ['first','wait']:
            base = totals(control)
            for label,k in [('per_issued',1),('per_original',2),('on_eligible',3)]:
                values = same[:,0]/same[:,k] - base[:,0]/base[:,k]
                low,high = np.quantile(values[1:],[.025,.975])
                rows.append(dict(year=year,venue=venue,method='same',control=control,
                                 metric=label,delta=values[0],low=low,high=high))
    return pd.DataFrame(rows)


def run(out):
    verify_inputs()
    for file in ['LOCK.sha256','PRICES.sha256']:
        subprocess.run(['sha256sum','--quiet','-c',file], cwd=HERE, check=True)
    df = pd.read_csv(HERE/'forecasts/calls.csv',float_precision='round_trip')
    _, expected = cohort()
    proof, checks = validated(HERE/'prices',expected)
    assert len(proof)==len(expected)
    ledger = records(df,proof)
    sums = summary(ledger)
    out.mkdir(parents=True,exist_ok=False)
    for file,frame in [('ledger',ledger),('summary',sums),('intervals',intervals(ledger)),('windows',checks)]:
        frame.to_csv(out/(file+'.csv'),index=False)
    print(sums.query('year==2026 and side==0')[['venue','rule','n','hit','eligible','waves','net','funded']].round(2).to_string(index=False))


if __name__=='__main__':
    ap=argparse.ArgumentParser()
    ap.add_argument('out',type=Path)
    run(ap.parse_args().out)
