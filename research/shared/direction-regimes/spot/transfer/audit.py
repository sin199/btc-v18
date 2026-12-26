"""Independent accounting, interval checks and frequency verdict for RG09."""
from hashlib import sha256
from pathlib import Path
import json
import sys

import numpy as np
import pandas as pd
from scipy.stats import binomtest

from spot.transfer.readback import DIR, frozen, blocks
from spot.transfer.rebuild import signals, endpoints
from spot.verify_raw import M,find_waves
from spot.verify_score import check_summary,close,month_key,scalar
from spot.prints.audit import matched

OUT = DIR/'results'
SIDES = dict(all=0,long=1,short=-1)


def groups(f):
    original = pd.read_csv(DIR.parent/'quality/locked/decisions.csv')
    dist = np.array([np.min(np.abs(original.t.to_numpy()-t))//M for t in f.index])
    s = np.sign(f.G.to_numpy())
    effects = {}
    for key in ['G','A','B','prior15','prior90']:
        effects[key] = np.sign(f[key].to_numpy())
    effects['prior15_fade'] = -effects['prior15']
    effects['prior90_fade'] = -effects['prior90']
    effects['always_up'] = np.ones(len(f),int)
    effects['always_down'] = -effects['always_up']
    arms = {k:(direction,np.full(len(f),True)) for k,direction in effects.items()}
    arms['all_G_short'] = s,s<0
    for key in ['F','short_rest','A_conflict','long_conflict']:
        arms[key] = s, f[key].eq(1).to_numpy()
    for key in ['A','B','always_down','prior15','prior90','prior15_fade','prior90_fade']:
        arms[key+'_on_F'] = effects[key], f.F.eq(1).to_numpy()
    return dist, arms


def statistics(f, q, waves):
    months = np.array(list(map(month_key,f.index)))
    distance, arms = groups(f)
    data = {}
    for d,block in q.groupby('lag'):
        assert block.t.tolist()==f.index.to_list()
        for k,(s,_) in arms.items():
            for name,method in [('any',scalar),('side',matched)]:
                recs = [method(int(a),r) for a,r in zip(s,block.itertuples(),strict=True)]
                data[k,d,name] = pd.DataFrame(recs)
    for (k,d,ref),v in data.items():
        other = data[k,540-d,ref]
        v['dual'] = v.right*other.right
        if ref=='any':
            v['early_dual'] = v.early*other.early
    def group(r):
        direction,flag = arms[r.model]
        scope = (distance >= 60) if r.sample=='far' else np.ones(len(f),bool)
        return direction, flag & scope
    ledger = pd.read_csv(OUT/'ledger.csv.gz')
    assert len(ledger)==len(f)*10 and not ledger.duplicated(['model','lag','t']).any()
    for (k,d),rec in ledger.groupby(['model','lag']):
        obs = data[k,d,'any']
        alt = data[k,d,'side']
        np.testing.assert_array_equal(rec.t,f.index)
        np.testing.assert_array_equal(rec.distance_min,distance)
        np.testing.assert_array_equal(rec.far,distance>=60)
        np.testing.assert_array_equal(rec.direction,arms[k][0])
        for col in ['right','early','net_bp']:
            close(rec[col],obs[col])
        close(rec.matched,alt.right)
        close(rec.matched_net_bp,alt.net_bp)
    summary = pd.read_csv(OUT/'summary.csv')
    assert len(summary)==len(arms)*24
    for r in summary.itertuples():
        s, keep = group(r)
        if SIDES[r.side]:
            keep &= s==SIDES[r.side]
        obs = data[r.model,r.lag,r.reference]
        check_summary(obs,keep,r)
        if r.n:
            bounds = binomtest(int(r.right),int(r.n)).proportion_ci(method='wilson')
            close([bounds.low,bounds.high],[r.lo,r.hi])
        issue = q.loc[q.lag==r.lag,'window_mismatch'].values>0
        assert r.sent==sum(keep & (s!=0)) and r.bad_window==sum(keep & issue)
        assert r.clean_right==sum(keep & ~issue & (obs.right.values>0))
    monthly = pd.read_csv(OUT/'monthly.csv.gz')
    assert len(monthly)==8*24*8
    for r in monthly.itertuples():
        s, mask = group(r)
        mask &= months==r.month
        work = data[r.model,r.lag,r.reference]
        assert [r.n,r.sent,r.right,r.dual,r.long,r.short]==[
            sum(mask),sum(mask & (s!=0)),sum(work.right[mask]),sum(work.dual[mask]),
            sum(mask & (s>0)),sum(mask & (s<0))]
    recall = pd.read_csv(OUT/'recall.csv')
    assert len(recall)==14*2*2*2*3
    for (k,sample,d,shift),table in recall.groupby(['model','sample','lag','shift']):
        sign,mask = group(next(table.itertuples()))
        touch = waves.touch.values+shift*1000
        decision = np.zeros(len(waves),int)
        for t,b in zip(f.index[mask],sign[mask],strict=True):
            i = np.searchsorted(touch,t+d*1000+5*M,side='left')
            if i<len(touch) and touch[i]<=t+d*1000+30*M:
                assert decision[i]==0
                decision[i]=b
        for r in table.itertuples():
            side = SIDES[r.market]
            use = waves.side.values==side if side!=0 else np.full(len(waves),True)
            z = (decision*waves.side.values)[use]
            assert (r.waves,r.aligned,r.opposite,r.miss)==(len(z),sum(z>0),sum(z<0),sum(z==0))
    return monthly,dict(groups=len(summary),monthly=len(monthly),recall=len(recall),ledger=len(ledger),
                        far=int(sum(distance>=60)),wave_count=len(waves))


def verdict(monthly):
    alt = pd.read_csv(OUT/'intervals.csv')
    index = np.random.default_rng(26122693).integers(24,size=(20000,24))
    assert len(alt)==8
    for r in alt.itertuples():
        subset = monthly[(monthly.reference==r.reference) & (monthly.lag==r.lag) &
                         (monthly['sample']==r.sample)]
        rates = {}
        for k in ['F','short_rest']:
            sub = subset[subset.model==k].sort_values('month')
            n,a = sub.n.to_numpy(),sub.right.to_numpy()
            with np.errstate(invalid='ignore'):
                rates[k] = np.r_[a.sum()/n.sum(),a[index].sum(1)/n[index].sum(1)]
        change = rates['F']-rates['short_rest']
        live = change[1:][np.isfinite(change[1:])]
        assert len(live)==r.draws and 20000-len(live)==r.empty
        ci = np.percentile(live,[2.5,97.5]) if len(live) else [np.nan,np.nan]
        close([r.rate,r.rest,r.delta,r.lower,r.upper],[rates['F'][0],rates['short_rest'][0],change[0],*ci])
    screen = alt.query("reference == 'any'").set_index(['sample','lag'])
    signs = [
        all(screen.at[('all',d),'rate']>=.70 for d in (180,360)),
        screen.at[('all',180),'lower']>0,
        screen.at[('all',360),'delta']>0,
        all(screen.at[('far',d),'delta']>0 for d in (180,360))]
    v = json.loads((OUT/'verdict.json').read_text())
    assert signs==[v['criteria'][k] for k in ['both_at_least_70','primary_lower_positive',
                                             'late_contrast_positive','far_both_positive']]
    count = monthly[(monthly.reference=='any')&(monthly.model=='F')&(monthly['sample']=='all')
                    &(monthly.lag==180)].sent
    assert v['eligible_for_followup']==all(signs)
    assert v['at_least_20_per_month_on_average']==(count.sum()>=480)
    assert v['joint_goal']==(all(signs) and count.sum()>=480)
    assert v['count']==count.sum() and v['per_month']==count.mean() and v['months_active']==(count>0).sum()
    return len(alt)


def run(cache,monthly,checks,out):
    if not __debug__:
        raise RuntimeError('assertions required')
    for key in ['TRANSFER_CODE','TRANSFER_LOCK','TRANSFER_RESULTS','TRANSFER_EVAL']:
        for row in (DIR.parent/(key+'.sha256')).read_text().splitlines():
            digest,path = row.split()
            assert sha256((DIR.parent/path).read_bytes()).hexdigest()==digest
    base = frozen()
    data = blocks(cache,checks)
    raw,prior,bad = signals(monthly,base,data)
    waves = find_waves(np.column_stack((raw[:,:4],(raw[:,4]>0).astype(int))))
    q = endpoints(monthly,base,data,prior,bad)
    by_month, info = statistics(base,q,waves)
    sample = pd.read_csv(checks)
    info.update(verified_intervals=verdict(by_month),directions=len(base)*2,alarms=len(base),windows=bad.size,
                mismatched=int(bad.sum()),quotes=len(q),reparsed_dates=len(sample),
                reparsed_records=int(sample.total_records.sum()),reparsed_seconds=int(sample.selected_seconds.sum()),
                fee_occurrences=int(q.events.sum()),no_quote=int((q.valid==0).sum()))
    with out.open('x') as f:
        json.dump(info,f,indent=2,sort_keys=True)
        f.write('\n')
    print(info)


if __name__=='__main__':
    run(*map(Path,sys.argv[1:]))
