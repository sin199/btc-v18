"""Evaluate frozen calendars, market opportunities and counterfactual directions."""
from pathlib import Path
import argparse
import subprocess
from model import ROOT, CAL, END, H, STEP, D, np, pd, market, outcomes, first_touch
from evidence import calls, boundaries, validated, MINUTE
from engine import FEES, STRESS, fees_with_funding, funding_cache, read_market, amount

RULES = ('V23','A1','hour','long','short')
DELAY = (15,89,90)


def assess(k, direction, first35, start, width, delay):
    if delay >= 90:
        return 'expired'
    if not k:
        return 'no25'
    required = (600+delay)*1000
    if start+width <= required:
        return 'late'
    if not first35:
        return 'no35'
    if direction not in (first35,2):
        return 'crossed'
    if start < required or direction == 2:
        return 'unclear'
    return 'eligible'


def event(r, b, steps, sides, y, proof):
    i, t = r.i, r.t
    k, touch = int(steps[i]), int(sides[i])
    left, width = (k-1)*STEP if k else 0, STEP
    ref = b.close.iat[i]
    close_side = int(y['first'][i])
    coarse = close_side if k>=4 and touch==close_side else 0
    if k == 3 or (k>3 and touch==2):
        bars = proof.get((r.venue,t+left))
        if bars is not None:
            high = bars.high.to_numpy() >= ref*1.0025-1e-8
            low = bars.low.to_numpy() <= ref*.9975+1e-8
            j = np.flatnonzero(high | low)[0]
            touch = 2 if high[j] and low[j] else 1 if high[j] else -1
            width = MINUTE
            left += j*MINUTE
    row = dict(year=r.year,venue=r.venue,i=i,t=t,day=i//D,reference=ref,
               first25=k,side25=touch,side35=close_side,first35=int(y['step'][i]),
               lower_ms=left,width_ms=width,coarse_side=coarse)
    for delay in DELAY:
        row[f'state{delay}'] = assess(k,touch,close_side,left,width,delay)
    return row


def path(s, i, t, b, y, funding):
    result = dict(fill=False, target=False, exit_kind='none', status='flat', entry=None,
                  exit=None, net=None, stress=None, funded=None, stress_funded=None)
    if s == 0:
        return result
    leg = y[s]
    result['status'] = leg['why'][i]
    if not leg['valid'][i]:
        return result
    entry = b.open.iat[i+2]
    price = leg['exit'][i]
    exit_t = t + STEP*int(leg['offset'][i])
    result.update(fill=True,entry=entry,exit=price,exit_kind=leg['reason'][i],target=leg['win'][i],
                  net=amount(entry,price,s,*FEES),stress=amount(entry,price,s,*STRESS))
    if funding is not None:
        for key, rates in [('funded',FEES),('stress_funded',STRESS)]:
            result[key] = fees_with_funding(entry, [(exit_t,price,1.,'exit')], s,t+STEP,funding,rates)[0]
    return result


def evaluate(df, proof):
    rows, pools = [], []
    for (year, venue), g in df.groupby(['year','venue']):
        b = market(year,venue,END)
        y = outcomes(b)
        steps, sides = first_touch(b)
        funding = funding_cache(*read_market(venue)) if year == 2026 else None
        idx = np.arange(CAL, END-H)
        for side in (1,-1):
            valid = (steps[idx]>=4)&(sides[idx]==side)&(y['first'][idx]==side)
            pools.append(dict(year=year,venue=venue,side=side,possible=int(valid.sum())))
        for r in g.itertuples(index=False):
            base = event(r,b,steps,sides,y,proof)
            i = r.i
            outcome = np.sign(b.close.iat[i+12]-b.open.iat[i+2])
            legs = {s:path(s,i,r.t,b,y,funding) for s in (1,-1,0)}
            for schedule in RULES[:2]:
                if not getattr(r,schedule+'_sent'):
                    continue
                for rule in RULES:
                    s = getattr(r,rule)
                    row = dict(**base, calendar=schedule,rule=rule,side=s,**legs[s],
                               right60=bool(s and s==outcome),coarse=bool(s and s==base['coarse_side']))
                    for delay in DELAY:
                        state = row[f'state{delay}']
                        hit = state=='eligible' and s==row['side35']
                        row[f'hit{delay}'] = hit
                        row[f'joint{delay}'] = hit and row['target']
                    rows.append(row)
    return pd.DataFrame(rows), pd.DataFrame(pools)


def summary(df, pools):
    rows = []
    for keys, g in df.groupby(['year','venue','calendar','rule'],sort=False):
        y,k,schedule,rule = keys
        p = pools[(pools.year==y)&(pools.venue==k)]
        for s in (0,1,-1):
            d = g[g.side==s] if s else g
            if not len(d):
                continue
            possible = (p[p.side==s] if s else p).possible.sum()
            state = d.state15.value_counts()
            eligible = state.get('eligible',0)
            row = dict(year=y,venue=k,calendar=schedule,rule=rule,side=s,n=len(d),
                       coarse=d.coarse.sum(),possible=possible,missed=possible-d.coarse.sum(),
                       eligible=eligible, hit=d.hit15.sum(),wrong=eligible-d.hit15.sum(),
                       rate=d.hit15.mean(), conditional=d.hit15.sum()/eligible if eligible else np.nan,
                       hit89=d.hit89.sum(),hit90=d.hit90.sum(),unclear89=d.state89.eq('unclear').sum(),
                       right60=d.right60.sum(),filled=d.fill.sum(),joint=d.joint15.sum(),
                       joint89=d.joint89.sum(),net=d.net.mean(),stress=d.stress.mean(),
                       funded=d.funded.mean(),stress_funded=d.stress_funded.mean())
            for name in ['late','crossed','no25','no35','unclear']:
                row[name] = state.get(name,0)
            assert eligible+sum(row[name] for name in ['late','crossed','no25','no35','unclear'])==len(d)
            rows.append(row)
    return pd.DataFrame(rows)


def intervals(df):
    rng = np.random.default_rng(2302)
    starts = rng.integers(0,90,(10000,13))
    days = ((starts[:,:,None]+np.arange(7))%90).reshape(10000,-1)[:,:90]
    rows = []
    for (year,k),g in df.groupby(['year','venue']):
        def part(schedule,rule):
            return g[(g.calendar==schedule)&(g.rule==rule)].set_index('i').sort_index()

        def rates(d):
            daily = d.groupby('day').hit15.agg(['sum','size']).reindex(range(275,365),fill_value=0)
            sums = daily.values[days].sum(axis=1)
            return sums[:,0]/sums[:,1]

        for test in ['own','V23','A1']:
            a = part('A1' if test=='own' else test, 'A1')
            b = part('V23' if test=='own' else test, 'V23')
            paired = test!='own'
            if paired:
                assert a.index.equals(b.index)
            level = .9875 if not paired else .95
            low,high = np.quantile(rates(a)-rates(b), [(1-level)/2,(1+level)/2])
            rows.append(dict(year=year,venue=k,calendar=test,coverage=len(a)/len(b),
                        gain=a.hit15.mean()-b.hit15.mean(),level=level,low=low,high=high,
                        fixed=int((a.hit15&~b.hit15).sum()) if paired else None,
                        broken=int((~a.hit15&b.hit15).sum()) if paired else None))
    return pd.DataFrame(rows)


def run(out):
    subprocess.run(['sha256sum','--quiet','-c','PRICES.sha256'],cwd=ROOT,check=True)
    df = calls()
    proof, checks = validated(ROOT/'complete',boundaries(df))
    rows,pools = evaluate(df,proof)
    table = summary(rows,pools)
    stats = intervals(rows)
    out.mkdir(parents=True, exist_ok=False)
    for name, frame in [('ledger',rows),('windows',checks),('pools',pools),('summary',table),('intervals',stats)]:
        frame.to_csv(out/f'{name}.csv',index=False)
    print(table[(table.side==0)&(table.rule==table.calendar)].to_string(index=False))
    print(stats.to_string(index=False))


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('out', type=Path)
    run(parser.parse_args().out)
