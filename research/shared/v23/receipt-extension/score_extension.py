"""Score frozen receipt actions against new settled market outcomes."""
from extend import (HERE, Path, sys, VENUES, MINUTE, H, GZIP, pin, read, np, pd, inputs,
                    tape, new_waves, price_table, KEY)

RULES=('all','cap','learn','hour','short')


def scope(q, delay, rule):
    lag = 1 if delay==15 else 2
    yes = q[f'{rule}{lag}'] if rule in ('cap','learn') else np.ones(len(q),bool)
    vote = q.hour if rule=='hour' else (-1 if rule=='short' else q.dual)
    avg = vote*(q[f'gross{lag}']-q[f'fund{lag}'])
    after = vote*(q[f'gross{lag+1}']-q[f'fund{lag+1}'])-q[f'fee{lag+1}']
    return q.assign(side=vote,acted=yes,right=vote*q[f'gross{lag}']>0,net=avg-q[f'fee{lag}'],
                    stress=avg-q[f'cost{lag}'],late=after,match=q[f'y{delay}'].eq(vote)&yes)


def bars(q):
    for d in (15,89):
        for name in RULES:
            f = scope(q,d,name)
            for side in (0,1,-1):
                r = f if not side else f[f.side==side]
                g = r[r.acted]
                have = int(g.net.notna().sum())
                yield dict(delay=d,rule=name,side=side,n=len(r),acted=len(g),valued=have,
                           unknown=len(g)-have,right=sum(g.right),acc=g.right.mean(),
                           net=g.net.mean(),stress=g.stress.mean(),extra_wait=g.late.mean(),
                           per_alert=(g.net.sum()/len(r) if have==len(g) and len(r) else np.nan),
                           waves=g.wave_id[g.match].nunique())


def coverage(q,waves):
    for d in (15,89):
        ok = waves[f'valid{d}'] & waves.ready
        for s in (0,1,-1):
            denominator=set(waves.wave_id[ok & (waves.side.eq(s) if s else True)])
            possible=q if s==0 else q[q[f'y{d}']==s]
            live = set(possible.wave_id[possible[f'y{d}'].eq(possible.dual)])
            assert live<=denominator
            for rule in RULES:
                f=scope(possible,d,rule)
                hits=set(f.wave_id[f.match])
                assert hits<=denominator
                yield dict(delay=d,side=s,rule=rule,eligible=len(denominator),caught=len(hits),
                           missed=len(denominator-hits),lost_vs_original=len(live-hits),
                           gained_vs_original=len(hits-live))


def reasons(q):
    for delay,lag in [(15,1),(89,2)]:
        for side in (0,1,-1):
            p=q if not side else q[q.dual==side]
            enough=p[f'group{lag}']>=15
            active=p[f'learn{lag}']
            yield dict(delay=delay,side=side,alerts=len(p),few_labels=sum(~enough),
                       failed_net=sum(enough&~active),accepted=sum(active),
                       best_expected=p[f'expected{lag}'].max(),min_group=p[f'group{lag}'].min())


def run(out):
    pin('ACTIONS')
    raw = read(HERE/'forecasts/candidates.csv')
    actions = read(HERE/'forecasts/actions.csv')
    groups = {n:[] for n in ('issues','members','summary','coverage','gates','data')}
    for k in VENUES:
        b,m,valid,_=tape(k)
        candidates=raw[raw.venue==k]
        p=price_table(k,b,m,valid,candidates[candidates.state=='sent'])
        a=actions[actions.venue==k]
        q=p.merge(a,on=KEY+['dual','week','bucket1','bucket2'],validate='1:1')
        assert len(q)==len(a)==len(p)
        w=new_waves(b,m,valid,inputs(b))
        lookup=w.set_index('j').reindex(q.j)
        q['wave_id']=lookup.wave_id.fillna(0).values.astype(np.int64)
        for delay in (15,89):
            q[f'y{delay}']=np.where(lookup[f'valid{delay}'].eq(True),lookup.side,0).astype(int)
        groups['issues'].append(q)
        groups['members'].append(w.assign(venue=k))
        for name,rows in [('summary',bars(q)),('coverage',coverage(q,w)),('gates',reasons(q))]:
            groups[name].extend(dict(venue=k,**r) for r in rows)
        groups['data'].append(dict(venue=k,bars=6*288,final_hour_excluded=H,complete=sum(valid),
                                   windows=len(w),raw=len(candidates),sent=len(a),outcome_unknown=int(sum(~q.complete))))
    out.mkdir(parents=True,exist_ok=False)
    for name,rows in groups.items():
        if name in ('issues','members'):
            pd.concat(rows,ignore_index=True).to_csv(out/f'{name}.csv.gz',index=False,compression=GZIP)
        else:
            pd.DataFrame(rows).to_csv(out/f'{name}.csv',index=False)


if __name__=='__main__':
    run(Path(sys.argv[1]))
