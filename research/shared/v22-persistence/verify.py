"""Independent arithmetic checks; never refit on evaluation data."""
from pathlib import Path
import sys
from scipy.special import expit
from model import (np,pd,read,tape,T,F,D,CUT,N,VENUES,SOURCES,H,HERE,
                   state,review,half,matrix,settlements)
from score04 import save

eq = np.testing.assert_array_equal


def close(a,b,eps=1e-10):
    np.testing.assert_allclose(a,b,atol=eps,rtol=0)


def labels(f,b,m):
    rows = []
    for r in f.itertuples():
        j = r.i
        # Array minute t ends at wall-clock t+1; test with an explicit local slice.
        window = m[(j+1)*5:][:66]
        hit = lambda t,h: int(r.side*(window[t+h-1,3]-window[t,0])>0)
        values = dict(second=hit(31,30))
        for name,w in [('d',1),('fresh',6)]:
            points = [hit(w,h) for h in (30,45,60)]
            values.update({name+str(h):v for h,v in zip(H,points)})
            values[name+'all'] = min(points)
        valid = (b[j+1,4]-r.limit)*r.side>0
        assert valid==r.valid and (valid and r.danger>=.32)==r.risk
        assert (valid and r.direction>0)==r.passed
        values['lost'] = int(any(r.side*(c-r.limit)<=0 for c in b[j+2:j+7,4])) if valid else np.nan
        values['same_end'] = hit(6,25)
        rows.append(values)
    return pd.DataFrame(rows)


def prefixes(f,sets,b,m,q):
    # Recompute with all later market rows physically removed, separately at each clock.
    probe = np.unique(np.r_[np.linspace(0,len(f)-1,25).astype(int),
                            np.where(np.diff(f.i>=CUT))[0],np.where(f.risk)[0][:2]])
    for j in probe:
        r = f.iloc[[j]].reset_index(drop=True)
        i,s = r.i.to_numpy(),r.side.to_numpy()
        end = int(i[0]+1)
        x = state(b[:end],q[:5*end],i,s)
        z = review(x,b[:end+1],r)
        u = half(z,b[:end+6],m[:5*(end+6)],q[:5*(end+6)],i,s)
        for key,frame in [('start',x),('review0',review(x,b[:end+1],r,False)),
                          ('review',z),('half',u),('price',u[['side','lead']])]:
            close(frame.to_numpy(),sets[key].iloc[[j]].to_numpy())
    return len(probe)


def models(f,a,sets,y,coeff):
    tr,te = (f.i<CUT-14).to_numpy(),(f.i>=CUT).to_numpy()
    assert tr.sum()>0 and ((f.i[tr].max()+1)*5+66)<CUT*5
    errors = []
    for name,g in coeff.groupby('model'):
        r = g.iloc[0]
        assert r.n==tr.sum()
        x = sets[r['info']][g.feature].to_numpy(float)
        med = np.nanmedian(x[tr],axis=0)
        close(med,g['median'])
        v = np.where(np.isfinite(x),x,med)
        avg = np.average(v[tr],axis=0)
        scale = np.sqrt(np.mean((v[tr]-avg)**2,axis=0))
        scale[scale<1e-10]=1
        close(avg,g['mean'])
        close(scale,g.scale)
        z = np.clip((v-avg)/scale,-5.,5.)
        w = g.weight.to_numpy()
        p = expit(z@w+r.intercept)
        residual = p[tr]-y[r.target].to_numpy()[tr]
        grad = np.r_[residual.sum(),z[tr].T@residual+w/.01]/tr.sum()
        errors.append(abs(grad).max())
        close(p[te],a[name])
    assert len(errors)==12 and max(errors)<1e-5
    for t in ['dall','d30','d45','d60']:
        for sign in (1,-1):
            v = y.loc[tr&(f.side==sign),t]
            close(a.loc[a.side==sign,'base_'+t],(v.sum()+1)/(len(v)+2))
    eq(a.choice,a.side*((a.p30>=.5)&(a.p60>=.5)))
    eq(a.later,a.side*(a.p_second>=.5))
    return max(errors)


def samples():
    # Each row is a count of how often each UTC day enters the paired resample.
    starts = np.random.default_rng(2204).integers(0,90,(10000,13))
    freq = np.zeros((10000,90),int)
    for n in range(90):
        freq[np.arange(len(freq)),(starts[:,n//7]+n%7)%90] += 1
    eq(freq.sum(1),np.full(len(freq),90))
    return freq


def scores(a,tests,freq,key,cis):
    days = ((a.i-CUT)//D).to_numpy()
    aggregate = lambda w: freq@np.bincount(days,weights=w,minlength=90)
    denom = aggregate(np.ones(len(a)))
    for r in tests.itertuples():
        base = (a[r.target]-a[r.base])**2
        full = (a[r.target]-a[r.new])**2
        delta = base-full
        interval = np.quantile(aggregate(delta)/denom,[.003125,.996875])
        close([base.mean(),full.mean(),delta.mean(),*interval],[r.reference,r.model,r.gain,r.lo,r.hi])
    for name,which,target in [
            ('30',a.i>=CUT,'d30'),('45',a.i>=CUT,'d45'),('60',a.i>=CUT,'d60'),
            ('all_three',a.i>=CUT,'dall'),('new_leg',a.i>=CUT,'second'),
            ('end_given_correct',a.d30==1,'d60'),('continue_given_correct',a.d30==1,'second'),
            ('continue_given_lead',a.lead>0,'second'),('recover',a.d30==0,'d60')]:
        hit = a[target]*which
        count = aggregate(which)
        assert count.min()>0
        lo,hi = np.quantile(aggregate(hit)/count,[.025,.975])
        cis.append(dict(**key,measure=name,n=which.sum(),right=hit.sum(),
                        rate=hit.sum()/which.sum(),lo95=lo,hi95=hi))


def costs(a,table,m,cash):
    masks = dict(all=(0,a.i>=CUT),kept=(0,a.choice!=0),review_all=(5,a.i>=CUT),
                 passed=(5,a.passed),second_all=(30,a.i>=CUT),second_kept=(30,a.later!=0))
    for r in table.itertuples():
        lag,mask = masks[r.origin]
        sub = a[mask&((a.side==r.side) if r.side else True)]
        side = sub.side.to_numpy()
        entry = 5*(sub.i.to_numpy()+1)+lag+r.wait
        opening = m[entry,0] if r.wait else m[entry-1,3]
        closing = m[entry+r.h-1,3]
        eq([len(sub),sum((closing-opening)*side>0),sum(closing==opening)],[r.n,r.right,r.flat])
        crossed = (entry+r.h)//480>entry//480
        charges = np.where(crossed,cash[(entry+r.h)//480*96],0.)
        funding = -1e4*side*charges/opening
        assert np.isfinite(funding).all() and sum(crossed)==r.settled and r.missing==0
        def after(fee,slip):
            paid = opening*(1+side*slip/1e4)
            received = closing*(1-side*slip/1e4)
            pnl = (received-paid)*side-(paid+received)*fee/1e4
            return 1e4*pnl/opening+funding
        base = after(5,2)
        close([base.mean(),after(10,5).mean(),funding.mean(),(base>0).mean()],
              [r.net_bp,r.after_stress,r.funding,r.positive])


def check(src,res,follow,dest):
    assert __debug__
    dest.mkdir(parents=True)
    audit,cis = [],[]
    freq = samples()
    old = read(HERE.parent/'v22-hold/results/history.csv.gz')
    for k in VENUES:
        b,m,q,_,_ = tape(k)
        cash = settlements(k,b)
        for track in SOURCES:
            key = dict(venue=k,track=track)
            def pick(path):
                rows = read(path)
                return rows[(rows.venue==k)&(rows.track==track)]
            f = read(src/f'{k}-{track}.csv')
            a = read(res/f'{k}-{track}.csv.gz')
            expected = labels(f,b,m)
            te = f.i>=CUT
            eq(f[te].to_numpy(),a[f.columns].to_numpy())
            eq(a.signal_ms,T+(1+a.i)*F)
            for col in expected.columns.drop('same_end'):
                eq(expected.loc[te,col],a[col])
            test = pick(follow/'predictions.csv.gz')
            eq(test.i,a.loc[a.valid,'i'])
            eq(test.same_end,expected.loc[te&f.valid,'same_end'])
            eq(test.original,a.loc[a.valid,'d30'])
            eq(test.fresh30,a.loc[a.valid,'fresh30'])
            for r in pick(follow/'decomposition.csv').itertuples():
                z = test[test.risk==r.risk]
                eq([len(z),z.original.sum(),z.same_end.sum(),z.fresh30.sum(),
                    (z.same_end>z.original).sum(),(z.same_end<z.original).sum()],
                   [r.n,r.original,r.same_end,r.fresh,r.gained,r.lost])
            if track=='legacy':
                for method,j,mask,name in [('V15',0,a.i>=CUT,'d'),('V17.1',1,a.passed,'fresh')]:
                    z = old[(old.venue==k)&(old.method==method)]
                    eq(z.i,a.i[mask]+j)
                    eq(z.side,a.side[mask])
                    for h in H:
                        eq(z['dir'+str(h)]>0,a.loc[mask,name+str(h)])
            sets = matrix(f,b,m,q)
            nprefix = prefixes(f,sets,b,m,q)
            g = models(f,a,sets,expected,pick(res/'weights.csv'))
            scores(a,pick(res/'score.csv'),freq,key,cis)
            costs(a,pick(res/'costs.csv'),m,cash)
            for r in pick(res/'events.csv').itertuples():
                z = pick(res/'event_rows.csv')
                z = z[z.rule==r.rule]
                if r.side:
                    z = z[z.side==r.side]
                hits = z.match.dropna()
                assert hits.is_unique and len(z)==r.events and len(hits)==r.hits
                assert r.hits+r.missed==r.events and r.hits+r.unmatched==r.signals
            row = dict(**key,ntrain=(f.i<CUT-14).sum(),purged=(te==False).sum()-(f.i<CUT-14).sum(),
                       ntest=len(a),train_last_label=T+(f.i[f.i<CUT-14].max()+1)*F+66*60000,
                       test_start=T+CUT*F,checks=nprefix*5,max_gradient=g,models=12)
            audit.append(row)
            print(row,flush=True)
    save(pd.DataFrame(audit),dest/'checks.csv')
    save(pd.DataFrame(cis),dest/'uncertainty.csv')


if __name__=='__main__':
    check(*map(Path,sys.argv[1:]))
