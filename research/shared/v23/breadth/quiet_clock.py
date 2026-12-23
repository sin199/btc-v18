"""Recalibrate tail ranks only among currently quiet BTC anchors, no new fit."""
from freeze_breadth import (Path,sys,HERE,D,H,WAVE,GROUPS,NAMES,read,json,GZIP,np,pd,
                            market,features,load,margin,vote,cap,check)


def generate(cache,out):
    check('ACTIONS','RESULTS')
    alt = load(cache)
    raw = read(HERE/'predictions/actions.csv.gz')
    schedules,threshold = [],[]
    for k,y in GROUPS:
        b,_,_,x = market(k,y)
        frames = features(b,alt)
        warm = np.isfinite(x.values).all(1)
        ready = warm & np.isfinite(frames[1].values).all(1)
        high,low,close = (np.rint(b[name]*10000) for name in ('high','low','close'))
        quiet = ((high.rolling(3).max()-low.rolling(3).min())*400<close).values
        old = raw.query('venue==@k and year==@y and old!=0')
        parts = []
        for d in range(275,len(b)//D,30):
            weights = json.loads((HERE/'predictions/models'/f'{k}-{y}-{d}.json').read_text())['models']
            c = np.arange((d-60)*D,d*D-H)
            cal = c[ready[c]&quiet[c]]
            assert not len(cal) or cal[-1]+H<d*D
            idx = np.arange(d*D,min((d+30)*D,len(b)-H))
            j = idx[warm[idx]]
            q = pd.DataFrame(dict(venue=k,year=y,day=d,j=j,t=b.t.values[j],quiet=quiet[j]))
            q['old'] = old.set_index('j').old.reindex(j,fill_value=0).values
            q['hour'] = np.sign(frames[0].return12.values[j]).astype(int)
            for name,frame in zip(NAMES,frames,strict=True):
                model = weights[name if name!='stale' else 'breadth']
                if name!='stale':
                    z = margin(model,frame.values[cal])
                    cuts = np.quantile(np.c_[z,-z],.9995,axis=0) if len(z) else [np.inf]*2
                    threshold.append(dict(venue=k,year=y,day=d,model=name,n=len(z),up=cuts[0],down=cuts[1]))
                mask = quiet[j] & (ready[j] if name!='stale' else np.isfinite(frame.values[j]).all(1))
                s = np.full(len(j),np.nan)
                s[mask] = margin(model,frame.values[j[mask]])
                q[name+'_score'] = s
                q[name+'_raw'] = vote(s,cuts)
            parts.append(q[q.old.ne(0)|q[[n+'_raw' for n in NAMES]].ne(0).any(axis=1)])
        calls = pd.concat(parts,ignore_index=True)
        for r in NAMES:
            calls[r] = cap(calls,y,r)
            assert calls.quiet[calls[r]=='sent'].all()
        np.testing.assert_array_equal(calls.j[calls.old.ne(0)],old.j)
        print(k,y,[int(sum(calls[r]=='sent')) for r in NAMES],flush=True)
        schedules.append(calls)
    out.mkdir(parents=True,exist_ok=False)
    pd.concat(schedules,ignore_index=True).to_csv(out/'actions.csv.gz',index=False,compression=GZIP)
    pd.DataFrame(threshold).to_csv(out/'cuts.csv',index=False)


if __name__=='__main__':
    generate(Path(sys.argv[1]),Path(sys.argv[2]))
