"""Post-result diagnostic on fixed opportunities. Never rerank or reschedule signals."""
from pathlib import Path
import argparse
from collections import defaultdict
from signals import np,pd,D,bars,PERIODS,old,inputs_check
from study import write


def sides(i,g,c):
    z = g.loc[i]
    return dict(Split=z.Split_side.values,Direct=z.Direct_side.values,Path=z.choice.values,
                ReverseHour=np.sign(c[i-12]-c[i]),Count=np.sign(z.possibleL-z.possibleS).values)


def fixed(table,k,phase,b,g,added,breaks):
    for stream in ['add','break']:
        if stream=='add':
            i = added.i.values
            end = i+12
            policy = sides(i,g,b[:,4])
            state = np.repeat('all',len(i))
            key,control = 'Split','Random'
            equal(policy[key],added.s)
            reference = added.net_bp.values
        else:
            choose = breaks[breaks.policy=='Choose']
            i = choose.i.values
            end = choose.j.values+12
            policy = {name:breaks[breaks.policy==name].action.values for name in ('Choose','Reaction','Follow')}
            policy['Fade'] = -policy['Follow']
            state = np.where(choose.held,'held','failed')
            key,control = 'Choose','Fade'
            reference = choose.net_bp.values
        price = b[i,4]
        entry = b[i+2,1]
        finish = b[end,4]
        netL,netS = (old.net(entry,finish,s) for s in (1,-1))
        baseline = (netL+netS)/2
        policy.update(Long=np.ones(len(i)),Short=-np.ones(len(i)),Random=np.zeros(len(i)),
                      Foresight=np.sign(finish-entry))
        table['ledger'].append(pd.DataFrame(dict(venue=k,phase=phase,stream=stream,i=i,end=end,state=state,
            alert=price,entry=entry,finish=finish,netL=netL,netS=netS,**policy)))
        for name,side in policy.items():
            p = (1+side)/2
            assert set(side)<={-1,0,1}
            net = netL*p+netS*(1-p)
            if name==key:
                np.testing.assert_allclose(net,reference,atol=1e-8)
            if name=='Foresight':
                np.testing.assert_allclose(net,np.maximum(netL,netS),atol=1e-8)
            right = p*(finish>price)+(1-p)*(finish<price)
            gross = (finish/entry-1)*1e4
            for label in ['all']+(['held','failed'] if stream=='break' else []):
                mask = np.ones(len(i),bool) if label=='all' else state==label
                move = np.r_[gross[mask],-gross[mask]]
                w = np.r_[p[mask],1-p[mask]]
                up = move>0
                def part(use):
                    return np.average(move[use],weights=w[use]) if w[use].sum() else np.nan
                tag = dict(venue=k,phase=phase,stream=stream,state=label)
                table['fixed'].append(dict(**tag,rule=name,n=sum(mask),longs=p[mask].sum(),
                    ties=sum(side[mask]==0),accuracy=right[mask].mean(),delayed=w[up].sum()/sum(mask),
                    gross_win=part(up),gross_nonwin=part(~up),net_bp=net[mask].mean(),
                    over_random=(net-baseline)[mask].mean()))
                if name==control:
                    changed = mask&(policy[key]!=side)
                    delta = reference-net
                    assert (abs(delta[mask&~changed])<1e-8).all()
                    table['difference'].append(dict(**tag,method=key,vs=control,n=sum(mask),
                        changed=changed.sum(),better=(delta[changed]>1e-8).sum(),
                        per_change=delta[changed].mean() if changed.any() else np.nan,
                        per_case=delta[mask].mean()))


def equal(a,b):
    np.testing.assert_array_equal(a,b)


def conditional(k,phase,b,g,missed,rows):
    eligible = set(g.loc[g.silent.astype(bool),'i'])
    for e,s,first,window in old.targets(b[:,4],b[:,1],PERIODS[phase][1]*D):
        if e not in missed:
            continue
        valid = np.array([j for j in window if j+2<=first and j in eligible],dtype=int)
        for both in [False,True]:
            i = valid
            if both:
                z = g.loc[i]
                i = i[((z.possibleL>0)&(z.possibleS>0)).values]
            if not len(i):
                continue
            pos = sides(i,g,b[:,4])
            pos.update(Long=np.ones(len(i)),Short=-np.ones(len(i)),Random=np.zeros(len(i)))
            for where in ('first','mean'):
                scores = {name:(1+s*(values[0] if where=='first' else values.mean()))/2
                          for name,values in pos.items()}
                rows.append(dict(venue=k,phase=phase,both=both,where=where,e=e,s=s,n=len(i),first_i=i[0],**scores))


def main(folder,out):
    if out.exists():
        raise FileExistsError(out)
    inputs_check()
    table = defaultdict(list)
    def read(n):
        return pd.read_csv(folder/(n+'.csv.gz'),float_precision='round_trip',low_memory=False)
    grids,alerts,breaks,overlap = map(read,['predictions','alerts','breaks','overlap'])
    for k in ('bn','okx'):
        b = bars(k)
        for phase in ['main','earlier']:
            def take(z):
                return z[(z.venue==k)&(z.phase==phase)]
            g = take(grids[grids.ready]).set_index('i',drop=False)
            added = take(alerts[alerts.method=='Split_add'])
            fixed(table,k,phase,b,g,added,take(breaks))
            z = take(overlap[overlap.method=='Split'])
            missed = set(z.loc[~z.base_early,'e'])
            conditional(k,phase,b,g,missed,table['conditional'])
            rebuilt = [r['e'] for r in table['conditional'] if r['venue']==k and r['phase']==phase
                       and r['where']=='first' and not r['both']]
            equal(rebuilt,z.loc[~z.base_early&z.silent_possible,'e'])
    events = pd.DataFrame(table['conditional'])
    for key,group in events.groupby(['venue','phase','both','where']):
        for side in (0,1,-1):
            z = group if side==0 else group[group.s==side]
            table['direction'].append(dict(zip(['venue','phase','both','where'],key),
                side=side,events=len(z),**z.iloc[:,8:].mean().to_dict()))
    write(out,table)


if __name__=='__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('folder',type=Path)
    parser.add_argument('--output',type=Path,required=True)
    args = parser.parse_args()
    main(args.folder,args.output)
