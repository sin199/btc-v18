"""Use the D8 dates, net amounts and overlap protocol on F8 frozen votes."""
from model_f8 import HERE, recent, np, pd, D, STEP
from importlib.util import spec_from_file_location, module_from_spec
spec=spec_from_file_location('d8_score',HERE.parent/'score.py')
score=module_from_spec(spec)
spec.loader.exec_module(score)
from pricing import prices
from engine import amount
from pathlib import Path
import argparse
import subprocess

MODELS=('g2','f0','f1','f8')


def priced(votes):
    for (period,v,h),g in votes.groupby(['period','venue','h'],sort=False):
        g = g.reset_index(drop=True)
        for d in ((0,2,5) if period=='90d' else (0,5)):
            if period=='90d':
                a=prices(v,g.t.to_numpy(),h,d)
                assert (a.reason!='').sum()==int(h==60 and d!=0)
            else:
                b=recent(v)
                np.testing.assert_array_equal(b.t.iloc[D:-13],g.t)
                i=np.arange(D,len(b)-13)+d//5
                c=b.close.to_numpy()
                a=pd.DataFrame(dict(entry=c[i],exit_px=c[i+h//5],reason='',fund_bp=np.nan))
            part=pd.concat([g,a],axis=1)
            part['delay']=d
            part['actual']=np.sign(part.exit_px-part.entry)
            yield part


def reports(f):
    for (period,v,h,delay),g in f.groupby(['period','venue','h','delay'],sort=False):
        y=g.actual.to_numpy()
        t=g.t.to_numpy()
        base=g.g2.to_numpy()
        on=base!=0
        valid=np.isfinite(y)&on
        matched=valid & (g.flow_ok.to_numpy()!=0)
        sparse=valid & score.spacing(t,base,h)
        blocks=(t-STEP)//score.SLOT_DAY
        right=base*y>0
        f0=g.f0.to_numpy()*y>0
        for key in MODELS:
            s=g[key].to_numpy()
            assert np.array_equal(on,s!=0)
            correct=s*y>0
            fixed=correct & ~right
            broken=right & ~correct
            n=valid.sum()
            assert right.sum()+fixed.sum()-broken.sum()==correct.sum()
            delta=fixed.astype(int)-broken.astype(int)
            up=valid & (y>0)
            down=valid & (y<0)
            lo,hi=score.ci(blocks-blocks[0],delta,valid)
            # On recent data omit funding, never substitute another venue's rate.
            funding=g.fund_bp.to_numpy() if period=='90d' else 0.
            a,b=g.entry.to_numpy(),g.exit_px.to_numpy()
            net=amount(a,b,s,5,2)-s*funding
            stress=amount(a,b,s,10,5)-s*funding
            equity=np.cumsum(np.r_[0.,net[sparse]])
            strong=(g.strong.to_numpy()!=0)&valid
            yield dict(period=period,venue=v,h=h,delay=delay,model=key,slots=len(y),issued=on.sum(),
                       n=n,hits=correct.sum(),fixed=fixed.sum(),broken=broken.sum(),net_hits=delta.sum(),
                       changed=((base!=s)&valid).sum(),accuracy=correct.sum()/n,
                       up=up.sum(),down=down.sum(),long_n=((s>0)&valid).sum(),short_n=((s<0)&valid).sum(),
                       up_recall=correct[up].mean(),down_recall=correct[down].mean(),
                       spaced_n=sparse.sum(),spaced_hits=correct[sparse].sum(),spaced_delta=delta[sparse].sum(),
                       ci_low_pp=lo,ci_high_pp=hi,includes_funding=int(period=='90d'),
                       net14=net[valid].mean(),net30=stress[valid].mean(),spaced_net14=net[sparse].mean(),
                       spaced_dd_bp=(np.maximum.accumulate(equity)-equity).max(),
                       flow_n=matched.sum(),flow_gain_vs_f0=correct[matched].sum()-f0[matched].sum(),
                       strong_n=strong.sum(),strong_hits=correct[strong].sum())


def triples(f):
    for (period,v,delay),g in f.groupby(['period','venue','delay'],sort=False):
        y=g.pivot(index='t',columns='h',values='actual')
        assert (np.diff(y.index)==STEP).all()
        for key in MODELS:
            s=g.pivot(index='t',columns='h',values=key)
            active=(s!=0).all(axis=1)&y.notna().all(axis=1)
            wrong=active & ((s*y)<=0).all(axis=1)
            right=active & ((s*y)>0).all(axis=1)
            worst,count,rows=score.streaks(wrong.to_numpy())
            yield dict(period=period,venue=v,delay=delay,model=key,n=active.sum(),
                       wrong=wrong.sum(),right=right.sum(),longest=worst,runs3=count,rows3=rows)


def run(out):
    subprocess.run(['sha256sum','--quiet','-c','LOCK.sha256'],cwd=HERE,check=True)
    subprocess.run(['sha256sum','--quiet','-c','LOCK.sha256'],cwd=HERE.parent,check=True)
    votes=pd.read_csv(HERE/'votes.csv.gz')
    f=pd.concat(priced(votes),ignore_index=True)
    s=pd.DataFrame(reports(f))
    old=pd.read_csv(HERE.parent/'results'/'summary.csv')
    for frame in [s,old]:
        assert len(frame.query('period=="90d" and model=="g2"'))==18
    check=lambda x:x.query('period=="90d" and model=="g2"').set_index(['venue','h','delay']).sort_index()
    a,b=check(s),check(old)
    for col in ('hits','issued','n','spaced_n','spaced_hits','net14','net30'):
        np.testing.assert_allclose(a[col],b[col],rtol=0,atol=1e-8)
    three=pd.DataFrame(triples(f))
    out.mkdir(parents=True,exist_ok=False)
    s.to_csv(out/'summary.csv',index=False,float_format='%.8f')
    three.to_csv(out/'triple.csv',index=False)
    episode=f.loc[f.t.between(score.INCIDENT,score.INCIDENT+4*STEP) & (f.delay==0)].copy()
    assert len(episode)==30 and (episode.actual==-1).all() and (episode.g2==1).all()
    episode.to_csv(out/'episode.csv',index=False,float_format='%.8f')
    recent_ledger=f.loc[f.period=='recent',['venue','t','h','delay','entry','exit_px','actual',
                                           'g2','f0','f1','f8','strong','flow_ok']]
    recent_ledger.to_csv(out/'recent.csv.gz',index=False,compression={'method':'gzip','mtime':0})
    print(s.query('h==30 and model=="f8"').round(4).to_string(index=False))


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('out',type=Path)
    run(p.parse_args().out)
