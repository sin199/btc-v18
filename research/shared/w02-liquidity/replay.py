"""W02 archival study. Reuses W01's unchanged event accounting and cost definitions."""
import argparse
from collections import defaultdict
from pathlib import Path
import subprocess
from liquidity import (HERE,ROOT,W01,N,D,START,DAYS,np,pd,raw_inputs,design,dispatch,fold,
                       strata,pair,targets,references)
import run as ledger


def score_pairs(x,b,data,d,train):
    # Evaluation only. Discard the final 12 candidate decisions of each segment here
    # so that every matching label is fully contained. Issuance stays continuous.
    ix = np.flatnonzero(data['ready'])
    tr = ix[(ix>=(d-90)*D)&(ix+12<(d-30)*D)]
    te = ix[(ix>=d*D)&(ix+12<(d+30)*D)]
    assert np.array_equal(tr[-1]+12,train['train_last'])
    group,space,_ = strata(data,tr)
    pairs,n = pair(b,te,d*D,(d+30)*D,group,space)
    train.update(test_eligible=n,test_matched=pairs.e.nunique())
    z = x.set_index('i')
    for m in ['Neutral',*data['groups']]:
        a = z.loc[pairs.pos,m+'_score'].to_numpy()
        h = z.loc[pairs.neg,m+'_score'].to_numpy()
        pairs[m] = (1+np.sign(a-h))/2
    return pairs


def diagnostic(table,k,pairs,results,grid,b):
    bprice,bopen = b[:,4],b[:,1]
    methods = ['Neutral','PricePair','Flow','FlowOI']+(['Book'] if k=='bn' else [])
    weighted = pairs[methods].mul(pairs.weight,axis=0).groupby(pairs.e).sum()
    for d in [0,*DAYS]:
        sample = weighted if not d else weighted[(weighted.index>=d*D)&(weighted.index<(d+30)*D)]
        for m in methods:
            table['ranking'].append(dict(venue=k,seg=d,method=m,n=len(sample),win=sample[m].mean(),
                    vs_price=(sample[m]-sample.PricePair).mean(),vs_flow=(sample[m]-sample.Flow).mean()))
    diff = weighted.FlowOI-weighted.PricePair
    days = diff.index.to_numpy()//D-275
    rng = np.random.default_rng(190202)
    idx = ((rng.integers(0,90,(10000,13,1))+np.arange(7))%90).reshape(10000,-1)[:,:90]
    denom = np.bincount(days,minlength=90)[idx].sum(1)
    sums = np.bincount(days,weights=diff,minlength=90)[idx].sum(1)
    draws = sums[denom>0]/denom[denom>0]
    lo,hi = np.quantile(draws,[.0125,.9875])
    a,e = results['FlowOI']
    old,ref = results['Neutral']
    passed = (e.early.sum()>ref.early.sum() and e.hit.sum()>=ref.hit.sum() and len(a)<=1.05*len(old)
              and (~a.hit).sum()<=(~old.hit).sum() and (~a.hit).mean()<=(~old.hit).mean())
    table['tests'].append(dict(venue=k,events=len(diff),delta=diff.mean(),lo=lo,hi=hi,
              valid=len(draws),ranking=len(draws)>=9900 and lo>0,alerts=passed,net=a.net_bp.mean()>0,
              direction_net=results['Direction'][0].net_bp.mean()>0))
    for m,(a,e) in results.items():
        base = {'Adaptive':'FlowOI','Book':'FlowOI','Direction':'FlowOI','FlowOI':'Neutral',
                'Flow':'PricePair'}.get(m,'Neutral')
        old,ref = results[base]
        table['changes'].append(dict(venue=k,method=m,base=base,
                new_early=(e.early&~ref.early).sum(),lost_early=(~e.early&ref.early).sum(),
                new_hits=(e.hit&~ref.hit).sum(),lost_hits=(~e.hit&ref.hit).sum(),
                flips=(grid[m]*grid[base]<0).sum(),delta_alerts=len(a)-len(old),
                delta_false=(~a.hit).sum()-(~old.hit).sum(),delta_net=a.net_bp.mean()-old.net_bp.mean()))
        if m=='Direction':
            continue
        reasons = []
        for row in e.itertuples():
            why = row.reason
            if why=='absent':
                slots = [i for i in range(row.e-12,min(row.e-1,row.first-1)) if i in grid.index
                         and row.d*(bprice[row.e]/bprice[i]-1)>=.0075-1e-12
                         and row.d*(bprice[row.e]/bopen[i+2]-1)>=.005-1e-12]
                cand = grid.loc[slots]
                assert len(cand)==row.usable
                over = cand[cand[m+'_score']>=cand[m+'_cut']]
                why = 'below' if over.empty else 'tie' if (over.choice==0).all() else 'cooldown'
            reasons.append(why)
        for reason,n in pd.Series(reasons).value_counts().items():
            table['misses'].append(dict(venue=k,method=m,reason=reason,n=n))


def main(out):
    if out.exists() or not __debug__:
        raise RuntimeError('Use a new directory and enable assertions')
    for wd,files in [(ROOT,['CHECKSUMS']),(W01,['INPUTS.sha256','SHA256SUMS','AUDIT.sha256']),
                     (HERE,['INPUTS.sha256']),(ROOT/'codex-b',['SHA256SUMS']),
                     (ROOT/'codex-b/versions',['SHA256SUMS'])]:
        for file in files:
            subprocess.run(['sha256sum','--quiet','-c',file],cwd=wd,check=True)
    table = defaultdict(list)
    for k in ('bn','okx'):
        print(k,flush=True)
        args = raw_inputs(k)
        b,mask = args[:2]
        data = design(k,*args)
        ref = references(k,b,mask)
        parts = []
        for d in DAYS:
            frame,detail,training = fold(b,data,ref,d)
            parts.append(frame)
            table['train_pairs'].append(training.assign(venue=k,seg=d))
            table['folds'].append(dict(venue=k,**detail))
        frame = pd.concat(parts,ignore_index=True)
        methods = dispatch(frame)
        grid = frame.set_index('i',drop=False)
        grid.index.name = None
        trace = frame.set_index('i').reindex(range(START,N-12))
        trace['ready'] = trace.choice.notna()
        table['decisions'].append(trace.reset_index().assign(venue=k))
        if k=='bn':
            archive = pd.read_csv(W01/'results/decisions.csv.gz')
            old = archive[(archive.venue==k)&archive.ready&(archive.phase=='archive')]
            np.testing.assert_array_equal(frame[['i','Neutral']],old[['i','Neutral']])
        test_pairs = []
        for j,d in enumerate(DAYS):
            z = score_pairs(frame,b,data,d,table['folds'][j-3])
            test_pairs.append(z.assign(venue=k,seg=d))
        pairs = pd.concat(test_pairs,ignore_index=True)
        table['test_pairs'].append(pairs)
        universe = [r for r in targets(b[:,4],b[:,1],N) if r[0]>=START+12]
        results = {}
        cash = ledger.settlements(k,b)
        for m in methods:
            tag = dict(venue=k,phase='archive',method=m)
            results[m] = ledger.measure(b,grid,m,universe,cash)
            ledger.log_method(b,*results[m],table,tag,DAYS)
        diagnostic(table,k,pairs,results,grid,b)
    out.mkdir(parents=True)
    for name,rows in table.items():
        data = pd.DataFrame(rows) if isinstance(rows[0],dict) else pd.concat(rows,ignore_index=True)
        zipped = name in ['train_pairs','test_pairs','events','decisions','alerts']
        data.to_csv(out/(name+('.csv.gz' if zipped else '.csv')),index=False,float_format='%.17g',
                    compression={'method':'gzip','mtime':0} if zipped else None)
    print(pd.DataFrame(table['tests']).to_string(index=False))


if __name__=='__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',type=Path,required=True)
    main(parser.parse_args().output)
