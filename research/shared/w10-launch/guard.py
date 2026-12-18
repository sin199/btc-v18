"""Single post-hoc high-volatility fallback; no tuning or revised base scores."""
import argparse
from collections import defaultdict
from pathlib import Path
import tempfile
from base10 import (np,pd,VENUES,SPLITS,D,T,F,indices,load,build,read,utc,grid,universe,lag,roll)
from combine import candidates
from audit09 import match,alerts,metrics,stress,ratio
from evaluate10 import paired,funding
from run10 import save
from verify10 import endpoints,ledger


def analyze(folder,source,out):
    tape,refs = load(folder)
    decisions = read(source/'decisions.csv.gz')
    records = defaultdict(list)
    for k in VENUES:
        b = tape[k][0]
        c = b[:,4]
        sig = np.sqrt(roll((1e4*np.log(c/lag(c)))**2,12))
        for phase in ('main','prior'):
            start,stop = SPLITS[phase]
            dec = decisions[(decisions.venue==k)&(decisions.period==phase)].set_index('i')
            frames = dict(candidates(dec,refs[k]))
            clean,last = frames['Clean'],frames['Last']
            limits = {d:np.quantile(sig[indices(d)[0]],.99) for d in clean.seg.unique()}
            cut = clean.seg.map(limits)
            assert all(indices(d)[0][-1]+12<d*D for d in limits)
            hot = sig[dec.index]>cut
            g = last.copy()
            g.loc[hot] = clean.loc[hot]
            valid = hot|dec.ready.astype(bool)
            # Cross-check group decisions using direct windows and the chosen score pair.
            manual = {}
            for r in g.itertuples():
                i = r.Index
                cur = np.sqrt(np.mean((np.log(c[i-11:i+1]/c[i-12:i])*1e4)**2))
                assert (cur>limits[int(r.seg)])==hot.at[i]
                if not valid.at[i] or (manual and i-next(reversed(manual))<=6):
                    continue
                if r.up!=r.down and max(r.up,r.down)>=r.cut:
                    manual[i] = 1 if r.up>r.down else -1
            assert manual==grid.sent(g[valid])
            events = universe(b,start,stop)
            book = {}
            for name,x in [('Clean',clean),('Last',last[dec.ready.astype(bool)]),('Guard',g[valid])]:
                issued = grid.sent(x)
                e,hits,near = match(b,events,x,issued)
                a = alerts(b,issued,x,hits,near)
                key = dict(venue=k,period=phase,method=name)
                book[name] = a,e
                ss = []
                for s in (0,1,-1):
                    m = metrics(a,e,s)
                    m['early_f1'] = ratio(2*m['early'],m['sent']+m['events'])
                    ss.append(dict(**key,**m))
                if name=='Guard':
                    if phase=='main':
                        funding(k,b,a)
                    records['alerts'].append(a.assign(**key,hot=hot.loc[a.i].to_numpy()))
                    records['events'].append(e.assign(**key))
                    records['stress'].extend(dict(**key,**r) for r in stress(b,a))
                    ledger(b,a,e,[u for u in endpoints(b,stop) if u[0]>=start+12],pd.DataFrame(ss))
                records['summary'].extend(ss)
            for method in ('Clean','Last'):
                records['tests'].append(dict(venue=k,period=phase,base=method,
                        **paired(phase,book[method],book['Guard'])))
            for n,r in book['Clean'][1].iterrows():
                if r.early:
                    i = int(r.i)
                    records['retention'].append(dict(venue=k,period=phase,i=i,utc=utc(i),e=r.e,
                        side=r.side,sigma=sig[i],cap=cut.at[i],hot=hot.at[i],ready=bool(dec.at[i,'ready']),
                        last_ratio=last.at[i,'score']/last.at[i,'cut'] if dec.at[i,'ready'] else np.nan,
                        Last=book['Last'][1].at[n,'early_reason'],Guard=book['Guard'][1].at[n,'early_reason']))
    save(out,records)


if __name__=='__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--input',type=Path,required=True)
    parser.add_argument('--output',type=Path,required=True)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as td:
        folder = Path(td)/'inputs'
        build(folder)
        analyze(folder,args.input,args.output)
