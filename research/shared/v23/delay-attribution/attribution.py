"""Separate receipt pricing from membership while comparing executable late policies."""
from frozen_day import (HERE, EXT, Path, sys, VENUES, MINUTE, H, D, FIRST, KEY, GZIP, np, pd,
                        pin, read, markets, ledger)
from waves import cluster
from label import classify

SAMPLES=('history','diagnostic2026','six_days','new_day')


def new_day():
    locked=read(HERE/'forecasts/actions.csv')
    c=read(HERE/'forecasts/candidates.csv')
    frames,waves=[],[]
    for venue in VENUES:
        b,m=markets(venue)
        p=ledger(venue,b,m,c[(c.venue==venue)&c.state.eq('sent')])
        keys=KEY+['dual','week','bucket1','bucket2']
        q=p.merge(locked[locked.venue==venue],on=keys,validate='1:1')
        assert len(q)==len(p)
        ticks=m[FIRST*5:]
        idx=np.arange(len(b)-FIRST-H)
        assert len(idx)==D-H
        base=classify(ticks,idx,0,0)
        _, first, side, close, end=base
        match=(side==close)&(side!=0)
        j=idx[match]
        t=b.t.values[FIRST+j]
        w=pd.DataFrame(dict(j=FIRST+j,t=t,side=side[match],touch=t+first[match]*MINUTE))
        w['wave_id']=cluster(w,30)*w.side
        look=w.set_index('j')
        q['wave_id']=look.wave_id.reindex(q.j,fill_value=0).values
        for delay,offset in [(15,1),(89,2)]:
            again=classify(ticks,j,offset,10+offset)[0]
            w[f'valid{delay}']=(again==w.side)&(w.t+delay*1000<=abs(w.wave_id)-10*MINUTE)
            true=w.set_index('j').assign(label=np.where(w[f'valid{delay}'],w.side,0).astype(int))
            q[f'y{delay}']=true.label.reindex(q.j,fill_value=0).values
        frames.append(q)
        waves.append(w.assign(venue=venue))
    return pd.concat(frames,ignore_index=True),pd.concat(waves,ignore_index=True)


def groups(f):
    older=read(HERE.parent/'receipt-test/results/ledger.csv.gz')
    return {'history':older[older.year<2026],'diagnostic2026':older[older.year==2026],
            'six_days':read(EXT/'results/issues.csv.gz'),'new_day':f}


def wave_count(f,on,delay):
    return f.wave_id[on & f[f'y{delay}'].eq(f.dual)].nunique()


def decompose(f,gate,vote):
    x=f[f'{gate}1'].to_numpy()
    y=f[f'{gate}2'].to_numpy()
    a=f.net1.to_numpy()
    b=f.net2.to_numpy()
    n=len(f)
    side=x&y
    price=(x*(b-a)).sum()
    member=((y.astype(int)-x)*b).sum()
    common=(side*(b-a)).sum()
    entered=(~x&y)@b
    exited=-((x&~y)@a)
    matrix=[x@a,x@b,y@a,y@b]
    total=matrix[-1]-matrix[0]
    np.testing.assert_allclose([price+member,common+entered+exited],total,atol=1e-8,rtol=0)
    return dict(side=vote,gate=gate,n=n,kept15=sum(x),kept89=sum(y),both=sum(side),
                only15=sum(x&~y),only89=sum(~x&y),early_early=matrix[0]/n,
                early_late=matrix[1]/n,late_early=matrix[2]/n,late_late=matrix[3]/n,
                delta=total/n,prices=price/n,membership=member/n,common_prices=common/n,
                added=entered/n,removed=exited/n,waves15=wave_count(f,x,15),
                waves15_at89=wave_count(f,x,89),waves89=wave_count(f,y,89),
                waves_both89=wave_count(f,side,89))


def late_rules(f,gate,side_filter):
    carry=f[f'{gate}1']
    refresh=f[f'{gate}2']
    yes=np.ones(len(f),bool)
    policies={'all':yes,'short':yes,'carry':carry,'refresh':refresh,'both':carry&refresh}
    for rule,on in policies.items():
        if rule=='short' and side_filter==1:
            continue
        tested=f[on]
        sign=-1 if rule=='short' else tested.dual
        gross=sign*tested.gross2
        net=sign*(tested.gross2-tested.fund2)-tested.fee2
        stress=net+tested.fee2-tested.cost2
        latest=sign*(tested.gross3-tested.fund3)-tested.fee3
        right=gross.gt(0)
        wave=tested.wave_id[tested.y89.eq(sign)].nunique()
        yield dict(gate=gate,rule=rule,side=side_filter,n=len(f),kept=len(tested),
                   right=sum(right),correct=right.mean(),net=net.mean(),stress=stress.mean(),
                   later=latest.mean(),per_alert=net.sum()/len(f),waves=wave)


def bootstrap(f,gate):
    old=f[f'{gate}2'].values
    keep=old&f[f'{gate}1'].values
    delta=(keep.astype(int)-old)*f.net2.values
    rng=np.random.default_rng(2315)
    draws=np.zeros((10000,2))
    for y in sorted(f.year.unique()):
        selected=f.year.values==y
        weekly=np.zeros((44,2))
        np.add.at(weekly,f.week.values[selected]-8,np.column_stack([np.ones(sum(selected)),delta[selected]]))
        take=rng.integers(len(weekly),size=(len(draws),len(weekly)))
        draws+=weekly[take].sum(1)
    lo,hi=np.quantile(draws[:,1]/draws[:,0],[.025,.975])
    intermediate=f.assign(both=keep,late_only=old&~keep,late=old)
    # Same-year, same-week, same-direction random removal from late accepts.
    expected=0.
    for _,same in intermediate[intermediate.late].groupby(['year','week','dual']):
        expected+=sum(same.both)*same.net2.mean()
    selected_net=f.net2.values[keep]
    return dict(gate=gate,n=len(f),late=sum(old),both=sum(keep),net_late=f.net2.values[old].mean(),
                net_both=selected_net.mean(),gain=delta.mean(),low=lo,high=hi,
                random_net=(expected/sum(keep) if sum(keep) else np.nan),
                difference_vs_matched=(selected_net.mean()-expected/sum(keep) if sum(keep) else np.nan),
                waves_late=wave_count(f,old,89),waves_both=wave_count(f,keep,89))


def run(out):
    pin('ACTIONS')
    f,w=new_day()
    emit={'attribution':[],'policies':[],'paired':[],'new_coverage':[]}
    for period,rows in groups(f).items():
        for k in VENUES:
            take=rows[rows.venue==k]
            assert len(take) and take[['net1','net2','net3']].notna().all().all()
            for gate in ('cap','learn'):
                if period=='history':
                    emit['paired'].append(dict(sample=period,venue=k,**bootstrap(take,gate)))
                for s in (0,1,-1):
                    q=take if not s else take[take.dual==s]
                    if not len(q):
                        continue
                    meta=dict(sample=period,venue=k)
                    emit['attribution'].append(dict(**meta,**decompose(q,gate,s)))
                    emit['policies'].extend(dict(**meta,**row) for row in late_rules(q,gate,s))
                if period=='new_day':
                    for d in (15,89):
                        split=w[(w.venue==k)&w[f'valid{d}']]
                        on=take[f'{gate}{1 if d==15 else 2}']
                        for side in (0,1,-1):
                            usable=split if side==0 else split[split.side==side]
                            side_mask=take.dual.eq(side) if side else np.ones(len(take),bool)
                            caught=wave_count(take,on&side_mask,d)
                            old=wave_count(take,side_mask,d)
                            assert caught<=old<=usable.wave_id.nunique()
                            emit['new_coverage'].append(dict(venue=k,gate=gate,delay=d,side=side,
                                usable=usable.wave_id.nunique(),full_hit=old,hit=caught,
                                miss=usable.wave_id.nunique()-caught))
    out.mkdir(parents=True,exist_ok=False)
    f.to_csv(out/'new_alerts.csv.gz',index=False,compression=GZIP)
    w.to_csv(out/'new_members.csv.gz',index=False,compression=GZIP)
    for key,rows in emit.items():
        pd.DataFrame(rows).to_csv(out/f'{key}.csv',index=False)


if __name__=='__main__':
    run(Path(sys.argv[1]))
