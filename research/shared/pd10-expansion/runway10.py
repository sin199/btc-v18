"""Post hoc attribution. No changes to filters or registered verdict."""
from audit10 import read,Path,np,pd,sys,same


def main(out):
    if out.exists() or not __debug__: raise ValueError('Use fresh path with assertions')
    g=read('results/ledger.csv')
    m=read('prices/bars.csv.gz')
    rows=[]
    for (v,t),z in m.groupby(['venue','bar_ms']):
        r=g[(g.venue==v)&(g.t==t)].iloc[0]
        if not r.right: continue
        # Anchor from the original tape, never the next open.
        rows.append((r,z.sort_values('t')))
    assert len(rows)==55
    old=read('../w11-expansion/inputs/earlier.csv.gz')
    data={}
    for v,file in [('bn','binance'),('okx','okx')]:
        data[v,'2024-12-16']=old[old.venue==v].c.to_numpy()
        data[v,'2025-12-16']=np.fromfile(Path(__file__).resolve().parent/'../..'/(file+'.bin'),'<f8').reshape(105120,-1)[:,4]
    stats=[]
    for r,z in rows:
        same(z.t,r.t+60000*np.arange(60))
        anchor=data[r.venue,r.start][r.i]
        first=np.flatnonzero((z.h/anchor-1>=.0025-1e-12)|(1-z.l/anchor>=.0025-1e-12))[0]
        assert first>=11
        for lag in (1,2,5,10):
            entry=z.o.iloc[lag]
            moves=r.wick*(z.c.to_numpy()[4::5][lag//5:]/entry-1)*1e4
            room=max(moves)
            stats.append(dict(venue=r.venue,t=r.t,side=r.wick,keep=int(r.full_send),lag=lag,
                first_min=first,min_lead=first-lag,entry=entry,max_favorable_close_bp=room,
                time_ok=int(first-lag>=10),room_ok=int(room>=50-1e-8),
                both=int(first-lag>=10 and room>=50-1e-8)))
    df=pd.DataFrame(stats)
    df.to_csv(out,index=False)
    for d in [df,df[df.keep==1]]:
        print(d.groupby('lag')[['time_ok','room_ok','both']].sum())


if __name__=='__main__':
    main(Path(sys.argv[1]))
