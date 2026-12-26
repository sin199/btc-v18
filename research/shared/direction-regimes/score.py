"""Evaluate sealed decisions without choosing a new model, clock, side or outcome."""
from pathlib import Path
import sys
import numpy as np
import pandas as pd
from inputs import EARLY, PRIMARY, LEVELS
from market import STOP, MIN, sha
from rank import KEYS
from observe import LOCKED_CALLS

LAGS = (1, 2, 5)
CONTROLS = ['G','A','U','J','long','short','follow','fade','rule']
UNIVERSE = ['R']+CONTROLS
BLOCKS = {'early': (EARLY,PRIMARY), 'primary':(PRIMARY,STOP)}
SIDES = {0:'all', 1:'long', -1:'short'}


def load(locked, observed):
    path = locked/'calls.csv.gz'
    assert sha(path.read_bytes()) == LOCKED_CALLS
    a = pd.read_csv(path)
    raw = pd.read_csv(observed/'outcomes.csv.gz', float_precision='round_trip')
    assert len(raw) == 3*len(a)
    obs = {}
    for d in LAGS:
        part = raw[raw.lag==d].reset_index(drop=True)
        np.testing.assert_array_equal(a.t, part.t)
        ratio = part.end.values / np.maximum(1, part.entry.values)
        good = np.asarray(part.valid==1)
        assert np.array_equal(good,(part.end>0)&(part.entry>0))
        obs[d] = dict(movement=np.where(good, np.sign(part.end-part.entry), 0),
                      ratio=np.where(good,ratio,np.nan), ok=good, full=part.full.values==1,
                      premium=part.funding_bp.values, settled=part.settlements.values,
                      prior=part.prior_minute.values, minute=part.minute.values, hit=part.side.values)
    return a, obs


def sides(a):
    direction = {k:np.sign(a['R' if k=='rare' else k].values) for k in KEYS}
    unit = np.ones(len(a), dtype=int)
    sign = a.s15.values
    rule = np.choose(a.state, [-sign,a.s240.values,sign])
    direction.update(long=unit, short=-unit, follow=sign, fade=-sign, rule=rule)
    return direction


def evaluate(s, o):
    ok, ratio = o['ok'], o['ratio']
    right = (o['movement']*s)>0
    displacement = (ratio-1)*1e4*s
    # Do not treat a missing funding mark as a zero payment.
    directional = np.where(s!=0, displacement, np.nan)
    paid = s*o['premium']
    net = directional-paid-7*(1+ratio)
    stress = directional-paid-15*(1+ratio)
    pre = o['full'] & (o['prior']<0)
    early = pre & (o['minute']>=5) & (o['hit']*s>0) & right
    return dict(good=right, usable=ok, flat=ok & (o['movement']==0), insufficient=~o['full'],
                event=o['settled'], no_mark=~np.isfinite(paid), paid=paid, gross=directional,
                net=net, stress=stress, positive_net=(net>0), early=early,
                pre_move=o['full'] & ~pre, instant=pre & (o['minute']>=0) & (o['minute']<5),
                untouched=pre & (o['minute']<0),
                ambiguous=pre & (o['minute']>=5) & (o['hit']==0),
                against=pre & (o['minute']>=5) & (o['hit']*s<0),
                lost=pre & (o['minute']>=5) & (o['hit']*s>0) & ~right)


def fraction(n, d):
    return n/d if d else np.nan


def average(x):
    y = x[np.isfinite(x)]
    return y.mean() if y.size else np.nan


def metrics(e, mask, both):
    n = int(mask.sum())
    p = {k:int(e[k][mask].sum()) for k in ('good','usable','flat','insufficient','event','no_mark',
          'positive_net','early','pre_move','instant','untouched','ambiguous','against','lost')}
    total = sum(p[k] for k in ('insufficient','early','pre_move','instant','untouched',
                                'ambiguous','against','lost'))
    assert total == n
    priced = np.isfinite(e['net'][mask]).sum()
    return dict(n=n, **p, acc=fraction(p['good'], n), both=int(both[mask].sum()),
                early_rate=fraction(p['early'], n), net_n=priced,
                **{k+'_bp':average(e[k][mask]) for k in ('gross','paid','net','stress')})


def save(rows, out, name):
    frame = pd.DataFrame(rows)
    frame.to_csv(out/(name+'.csv'), index=False, float_format='%.10g')
    return frame


def strata(a, obs, direction, out):
    ts = pd.to_datetime(a.t,unit='ms',utc=True)
    month = ts.dt.strftime('%Y-%m').values
    months = pd.period_range('2022-12','2026-11', freq='M').astype(str).to_numpy()
    quarters = months[np.searchsorted(months,month)//3*3]
    years = months[np.searchsorted(months,month)//12*12]
    groups = {'quarter':(quarters,months[::3]), 'year':(years,months[::12]),
              'state':(np.take(LEVELS,a.state),LEVELS)}
    summary, cells, monthly, flow, lift = [], [], [], [], []
    for key in KEYS:
        s = direction[key]
        scores = {d:evaluate(s, obs[d]) for d in LAGS}
        joint = scores[2]['good'] & scores[5]['good']
        acts = a[key+'_act'].values
        allowed = np.ones(len(a),bool) if key in ['V','N'] else a.common.values==1
        for block,(start,stop) in BLOCKS.items():
            valid = (a.t.values>=start)&(a.t.values<stop)&allowed
            take = valid&(acts==1)
            assert (s[take]!=0).all()
            for label, active in [('all',valid), ('unranked',valid&(acts==0)),
                                  ('blocked',valid&(acts==-1)), ('released',take)]:
                for sign, side in SIDES.items():
                    mask = active if not sign else active&(s==sign)
                    flow.append(dict(period=block, key=key, stage=label, side=side,
                                     **metrics(scores[2],mask,joint)))
            for d in LAGS:
                e = scores[d]
                for sign, side in SIDES.items():
                    chosen = take if not sign else take&(s==sign)
                    summary.append(dict(period=block, key=key, lag=d, side=side,
                                        **metrics(e,chosen,joint)))
                    for group,(values,levels) in groups.items():
                        for level in levels:
                            mask = values==level
                            if not (valid&mask).any() and group!='state':
                                continue
                            cells.append(dict(period=block, key=key, lag=d, side=side,
                                              group=group, level=level, eligible=int((mask&valid).sum()),
                                              **metrics(e,chosen&mask,joint)))
                # Align counts within month x actual state x predicted side. No cooldown emulation.
                frame = pd.DataFrame(dict(month=month,state=a.state,side=s,take=take,
                                           correct=e['good'], early=e['early'])).loc[valid]
                bucket = frame.groupby(['month','state','side'])
                count = bucket['take'].sum()
                n = int(count.sum())
                hits = int(e['good'][take].sum())
                matched = float((count*bucket['correct'].mean()).sum())
                expected = float((count*bucket['early'].mean()).sum())
                lift.append(dict(period=block, key=key, lag=d, n=n, hits=hits,
                                 expected=matched, gain=fraction(hits-matched,n),
                                 early=int(e['early'][take].sum()), expected_early=expected))
        for m in months:
            mask = (month==m)&(acts==1)
            for sign, side in SIDES.items():
                chosen = mask if not sign else mask&(s==sign)
                detail = metrics(scores[2],chosen,joint)
                n = detail['n']
                monthly.append(dict(month=m,key=key,side=side,**detail,
                                    correct1=scores[1]['good'][chosen].sum(),
                                    correct5=scores[5]['good'][chosen].sum(),
                                    freq20=int(n>=20),acc70=int(n>0 and detail['good']*10>=n*7)))
    save(summary,out,'summary')
    save(cells,out,'strata')
    save(monthly,out,'monthly')
    save(flow,out,'funnel')
    save(lift,out,'uniform')


def compare(a, obs, sign, out):
    rows, continuity = [], []
    clocks = {k:a[k+'_act'].values==1 for k in KEYS}
    clocks['all'] = a.common.values==1
    for period,(start,stop) in BLOCKS.items():
        within = (a.t.values>=start)&(a.t.values<stop)
        for lag in LAGS:
            y = obs[lag]['movement']
            for clock in ['R','G','A','U','J','rare','all']:
                mask = within&clocks[clock]
                own = clock if clock!='all' else 'R'
                correct = y*sign[own] > 0
                for key in UNIVERSE:
                    other = y*sign[key] > 0
                    for level in (['all']+LEVELS if clock in ('G','R') else ['all']):
                        cell = mask if level=='all' else mask & (a.state.values==LEVELS.index(level))
                        n = cell.sum()
                        match = (sign[own]==sign[key]) & cell
                        plus = (cell & correct & ~other).sum()
                        minus = (cell & ~correct & other).sum()
                        rows.append(dict(period=period, lag=lag, clock=clock, state=level, own=own,
                                   challenger=key, n=n, agree=match.sum(), abstain=(cell&(sign[key]==0)).sum(),
                                   correct_own=correct[cell].sum(), correct_other=other[cell].sum(),
                                   only_own=plus, only_other=minus, change=fraction(plus-minus,n)))
            for old,new in [('G','R'),('U','A'),('A','R'),('G','J'),('R','rare'),
                            ('A','V'),('V','N'),('A','N')]:
                x, z = clocks[old], clocks[new]
                p, q = sign[old], sign[new]
                groups = {'common_agree':x&z&(p==q), 'common_opposite':x&z&(p!=q),
                          'dropped_by_rank':x&(a[new+'_act'].values==0),
                          'dropped_by_cooldown':x&(a[new+'_act'].values<0),
                          'new_without_coin':z&~x&(a.common.values==0),
                          'new_rank':z&(a[old+'_act'].values==0)&(a.common.values==1),
                          'old_blocked':z&(a[old+'_act'].values<0)&(a.common.values==1)}
                if old in ('V','N'):
                    groups['new_without_coin'] = np.zeros(len(a),bool)
                    groups['new_rank'] = z&(a[old+'_act'].values==0)
                    groups['old_blocked'] = z&(a[old+'_act'].values<0)
                assert np.array_equal(np.array(list(groups.values())).sum(0),(x|z).astype(int))
                for name,part in groups.items():
                    for side,label in SIDES.items():
                        chosen = part&within
                        if side:
                            chosen = chosen&(np.where(z,q,p)==side)
                        continuity.append(dict(period=period,lag=lag,old=old,new=new,stage=name,side=label,
                                    n=int(chosen.sum()), common=int((chosen&(a.common.values==1)).sum()),
                                    before=int((chosen&x&(y*p>0)).sum()),after=int((chosen&z&(y*q>0)).sum())))
    save(rows,out,'same_clock')
    save(continuity,out,'replacements')


def main(locked, observed, out):
    assert __debug__
    a, obs = load(locked, observed)
    predicted = sides(a)
    out.mkdir(exist_ok=False)
    strata(a,obs,predicted,out)
    compare(a,obs,predicted,out)


if __name__ == '__main__':
    main(*map(Path, sys.argv[1:]))
