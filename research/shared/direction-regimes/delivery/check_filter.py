"""Recalculate all filter ranks with integer arithmetic, and scores directly from minute archives."""
from pathlib import Path
import csv
import gzip
import sys
import json
import numpy as np
import pandas as pd
from audit_results import probe
from check_inputs import series, M

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent


def rules():
    def records(p):
        with gzip.open(p,'rt') as source:
            return {int(row['t']):{k:int(v) for k,v in row.items()} for row in csv.DictReader(source)
                    if int(row['G_act'])==1}
    a = records(ROOT/'depth/locked/calls.csv.gz')
    b = records(ROOT/'locked/calls.csv.gz')
    chosen = pd.read_csv(HERE/'selection.csv')
    assert chosen.t.tolist()==sorted(t for t in a if a[t]['available'])
    rows = []
    for q in chosen.itertuples():
        t = q.t
        side = np.sign(a[t]['D'])
        assert side==q.direction
        scores = []
        flags = []
        for name in ('D','G','Y','B0'):
            source = b[t] if name=='G' else a[t]
            n = source[name+'_n']
            relative = np.sign(source[name])*side
            numerator = int(relative)*(n-source[name+'_ge'])
            scores.append((numerator,max(n,1)))
            flags.append(relative>0)
        low = scores[0]
        for u,v in scores:
            if u*low[1]<v*low[0]:
                low = (u,v)
        assert low[0]*q.joint_den==low[1]*q.joint_num
        assert scores[0][0]*q.own_den==scores[0][1]*q.own_num
        window = [r for r in rows if 0<t-r[0]<=10368000000]
        assert len(window)==q.n
        for j,(u,v) in enumerate([low,scores[0]]):
            count = sum(r[j+1][0]*v<=u*r[j+1][1] for r in window)
            assert count==[q.at_most,q.own_at_most][j]
            keep = len(window)<40 or count>=len(window)//5+1
            assert int(keep)==[q.screen,q.single][j]
        assert int(all(flags))==q.unanimous
        rows.append((t,low,scores[0]))
    return chosen,{k:np.array([np.sign(a[t][k]) for t in chosen.t]) for k in ('D','G','Y','B0')}


def review(cache,dest):
    c,pred = rules()
    p,mark,fee = [series(cache,k) for k in ('perp','mark','fee')]
    op,hi,lo,close = np.rint(p[:,1:5]*100).astype('int64').T
    k = np.searchsorted(p[:,0],c.t.values)
    assert np.array_equal(p[k,0],c.t)
    active = p[:,5]>0
    report = HERE/'screen_results'
    scores = pd.read_csv(report/'summary.csv')
    individual = pd.read_csv(report/'individual.csv')
    month = pd.read_csv(report/'monthly.csv')
    intervals = pd.read_csv(report/'intervals.csv')
    rec = pd.read_csv(report/'recall.csv')
    waves = pd.read_csv(ROOT/'observed/primary_waves.csv.gz')
    months = pd.to_datetime(c.t,unit='ms',utc=True).dt.strftime('%Y-%m').to_numpy()
    assert len(set(months))==36
    np.testing.assert_array_equal(individual[['t','side','kept']],c[['t','direction','screen']])
    decision = dict(all=np.ones(len(c),bool),screen=c.screen.values==1,
                    excluded=c.screen.values==0,single=c.single.values==1,unanimous=c.unanimous.values==1)
    joint,initial = {},{}
    samples = np.vstack([np.arange(36),np.random.default_rng(26122604).choice(36,(10000,36))])
    for d in (1,2,5):
        ix = k+d
        end = ix+30
        good = active[ix]&active[end]
        change = op[end]-op[ix]
        first,way = probe(hi,lo,ix,op[ix],30)
        was = probe(hi,lo,k,close[k-1],d)[0]
        complete = np.logical_and.reduce([active[k+j] for j in range(d+31)])
        valid = complete&(was<0)&(first>=5)
        gross = change*10000/op[ix]
        charge = end//480
        financing = np.where(charge==ix//480,0.,mark[charge*480-1,1]*fee[charge,1]*1e6/op[ix])
        fraction = (op[ix]+op[end])/op[ix]
        rates = {}
        for rule in scores.rule.unique():
            selection = decision.get(rule,decision['screen'])
            s = pred[rule[5:] if rule.startswith('same_') else 'D']
            hit = good&(change*s>0)
            early = valid&hit&(way*s>0)
            if d in (2,5):
                joint[rule] = hit if d==2 else joint[rule]&hit
                initial[rule] = early if d==2 else initial[rule]&early
            net = (gross-financing)*s-7*fraction
            stress = (gross-financing)*s-15*fraction
            if rule=='all':
                np.testing.assert_array_equal(individual['hit'+str(d)],hit)
                if d==2:
                    np.testing.assert_allclose(individual.net_bp,net,rtol=1e-8,atol=1e-8)
                    np.testing.assert_allclose(individual.stress_bp,stress,rtol=1e-8,atol=1e-8)
            for r in scores[(scores.rule==rule)&(scores.lag==d)].itertuples():
                u = selection if r.side=='all' else selection&(s==(1 if r.side=='long' else -1))
                assert u.sum()==r.n and hit[u].sum()==r.good and early[u].sum()==r.early
                np.testing.assert_allclose([net[u&good].mean(),stress[u&good].mean()],
                                           [r.net_bp,r.stress_bp],rtol=1e-8,atol=1e-8)
                if d==5:
                    assert r.both==joint[rule][u].sum() and r.early_both==initial[rule][u].sum()
            for r in rec[(rec.rule==rule)&(rec.lag==d)].itertuples():
                w = waves if r.side=='all' else waves[waves.side==(1 if r.side=='long' else -1)]
                arrived = c.t.values[selection]+M*d
                pos = np.searchsorted(arrived,w.touch.values-5*M,side='right')-1
                seen = (pos>=0)&(arrived[pos]>=w.touch.values-30*M)
                code = s[selection][pos]*w.side.values
                assert r.aligned==(seen&(code>0)).sum() and r.opposite==(seen&(code<0)).sum()
                assert r.no_alert==(~seen).sum()
            counts,correct = [],[]
            for r in month[month.rule==rule].sort_values('month').itertuples():
                u = selection&(months==r.month)
                assert u.sum()==r.n and hit[u].sum()==getattr(r,'hit'+str(d))
                counts.append(r.n)
                correct.append(hit[u].sum())
            rates[rule] = np.array(correct)[samples].sum(1)/np.array(counts)[samples].sum(1)
        for r in intervals[intervals.lag==d].itertuples():
            diff = rates['screen']-rates[r.versus]
            np.testing.assert_allclose([r.estimate,r.low,r.high],
                        [diff[0],*np.percentile(diff[1:],[1.25,98.75])],atol=1e-9)
    np.testing.assert_array_equal(individual.both,joint['all'])
    np.testing.assert_array_equal(individual.early_both,initial['all'])
    info = dict(ranks=len(c),retained=int(c.screen.sum()),summary=len(scores),month_rows=len(month),
                recall=len(rec),intervals=len(intervals))
    print(info)
    with dest.open('x') as stream:
        print(json.dumps(info,sort_keys=True,indent=2),file=stream)


if __name__=='__main__':
    assert __debug__
    review(*map(Path,sys.argv[1:]))
