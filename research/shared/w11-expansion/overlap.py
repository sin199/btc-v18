"""Post-hoc check of distinct early events and the cost of a fixed merge, no refitting."""
from model11 import np,pd,read,W10,Path,sys,BANDS,D,ROOT
from verify10 import endpoints
import subprocess


def run(src,dest):
    assert not dest.exists() and __debug__
    subprocess.run(['sha256sum','--quiet','-c','SHA256SUMS'],cwd=W10,check=True)
    def files(folder,method):
        def frame(n):
            z = read(folder/(n+'.csv.gz'))
            if 'year' in z:
                z = z[z.year=='recent']
            return z[z.method==method]
        return frame('alerts'),frame('events')
    ca,ce = files(W10/'results','Clean')
    sa,se = files(src,'Shape')
    rows,details = [],[]
    for k,width in [('bn',10),('okx',9)]:
        b = np.fromfile(ROOT/('binance.bin' if k=='bn' else 'okx.bin'),'<f8').reshape(-1,width)
        for period in ['prior','main']:
            lo,hi = [d*D for d in BANDS[period]]
            events = [(e,s,f,[j for j in slots if j<hi-12]) for e,s,f,slots in endpoints(b,hi) if e>=lo+12]
            filt = lambda tab:tab[(tab.venue==k)&(tab.period==period)]
            old,new = filt(ca).set_index('i'),filt(sa).set_index('i')
            oc,nc = filt(ce).set_index('e'),filt(se).set_index('e')
            np.testing.assert_array_equal(oc.index,nc.index)
            np.testing.assert_array_equal(oc[['side','first']],nc[['side','first']])
            def replay(sig):
                early,hits,used = set(),set(),set()
                for e,s,f,slots in events:
                    for i in slots:
                        if i not in used and sig.get(i)==s:
                            used.add(i)
                            hits.add(e)
                            if 300*(f-i)-15>=600:
                                early.add(e)
                            break
                return hits,early
            h0,e0 = replay(old.side.to_dict())
            h1,e1 = replay(new.side.to_dict())
            for h,e,ref in [(h0,e0,oc),(h1,e1,nc)]:
                assert h==set(ref.index[ref.i.notna()]) and e==set(ref.index[ref.early])
            # Input streams are already cooled. On a simultaneous alert keep Clean.
            # A skipped alert does not re-arm its own input stream.
            merged = {}
            last = -100
            for i in sorted(set(old.index)|set(new.index)):
                if i-last>=7:
                    merged[i] = int(old.at[i,'side'] if i in old.index else new.at[i,'side'])
                    last = i
            h2,e2 = replay(merged)
            j,s = np.array(list(merged)),np.array(list(merged.values()))
            x,y = b[j+2,1],b[j+12,4]
            net = (s*10000*(y-x)-2*(x+y)-5*(x*(1+s*.0002)+y*(1-s*.0002)))/x
            rows.append(dict(venue=k,period=period,events=len(events),clean_n=len(old),shape_n=len(new),
                clean_early=len(e0),shape_early=len(e1),shared=len(e0&e1),shape_only=len(e1-e0),
                clean_only=len(e0-e1),shape_only_no_clean_hit=len(e1-h0),merge_n=len(j),
                merge_hits=len(h2),merge_early=len(e2),new_early=len(e2-e0),lost_early=len(e0-e2),
                clean_false=len(old)-len(h0),merge_false=len(j)-len(h2),merge_net_bp=net.mean(),
                clean_early_f1=2*len(e0)/(len(old)+len(events)),merge_early_f1=2*len(e2)/(len(j)+len(events))))
            for e,s,f,_ in events:
                details.append(dict(venue=k,period=period,e=e,utc=oc.at[e,'utc'],side=s,first=f,
                    clean_hit=e in h0,shape_hit=e in h1,merge_hit=e in h2,
                    clean_early=e in e0,shape_early=e in e1,merge_early=e in e2))
    dest.mkdir()
    pd.DataFrame(rows).to_csv(dest/'comparison.csv',index=False)
    pd.DataFrame(details).to_csv(dest/'by_event.csv',index=False)


if __name__=='__main__':
    run(Path(sys.argv[1]),Path(sys.argv[2]))
