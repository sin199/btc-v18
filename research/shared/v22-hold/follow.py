"""Exploratory tests independent of the preregistered comparisons."""
from pathlib import Path
import sys,json
from market import np,pd,read,D,CUT
from hold import stats


def run(legacy,src,out):
    table=read(src/'history.csv.gz')
    draws=np.random.default_rng(2203).integers(90,size=(10000,13))
    days=((draws[:,:,None]+np.arange(7))%90).reshape(10000,-1)[:,:90]
    items=[]
    def add(name,part):
        row=dict(venue=k,method=version,part=name,**stats(part),retained=len(part)/len(z))
        def total(block,weights):
            daily=np.bincount((block.i.to_numpy()-CUT)//D,weights=weights,minlength=90)
            return daily[days].sum(1)
        for h in [30,60]:
            def estimates(block):
                flag=(block[f'dir{h}']>0).to_numpy()
                n=total(block,np.ones(len(flag)))
                return np.divide(total(block,flag),n,where=n>0,out=np.full(len(n),np.nan))
            w=estimates(part)
            row[f'lo{h}'],row[f'hi{h}']=np.nanquantile(w,[.00625,.99375])
            row[f'missed_correct{h}']=int((z[f'dir{h}']>0).sum()-row[f'right{h}'])
            row[f'delta{h}']=row[f'acc{h}']-(z[f'dir{h}']>0).mean()
            row[f'diff_lo{h}'],row[f'diff_hi{h}']=np.nanquantile(w-estimates(z),[.00625,.99375])
        items.append(row)
    for k in ['bn','okx']:
        freeze=read(src/f'{k}-scores.csv.gz').set_index('i')
        legacy_data=pd.DataFrame(json.loads((legacy/(k+'.json')).read_text())).set_index('i')
        for version in ['V15','V17.1','V22']:
            z=table[(table.venue==k)&(table.method==version)].sort_values('i')
            add('all',z)
            for n in range(3):
                add(f'fold{n+1}',z[(z.i-CUT)//(30*D)==n])
            keep=[]
            for i in z.i:
                if not keep or i-keep[-1]>=13:
                    keep.append(i)
            add('nonoverlap',z[z.i.isin(keep)])
            if version=='V15':
                for name,t in z.groupby('why'):
                    add(name,t)
                comparisons=freeze.loc[z.i,['score30','score60']].to_numpy()
                sign=z.side.to_numpy()[:,None]
                aligned=(comparisons-.5)*sign
                agree=(aligned>0).all(1)
                opposite=(aligned<0).all(1)
                for name,domain in [('agree',agree),('opposite',opposite),('other',~(agree|opposite))]:
                    add(name,z[domain])
            if version=='V17.1':
                tag=legacy_data.loc[z.source_i,'shape'].to_numpy()
                for name in sorted(set(tag)):
                    add(name,z[tag==name])
    out.mkdir(parents=True)
    pd.DataFrame(items).to_csv(out/'follow.csv',index=False,float_format='%.12g')


if __name__=='__main__':
    run(*map(Path,sys.argv[1:]))
