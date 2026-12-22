"""Post-score exclusion analysis registered in CHECK.md. No writes to frozen outputs."""
from gather import HERE,Path,D,H,STEP,sys,SETS,np,pd,tape,verify
from model_flow import PRICE,windows,block_fit,direction


def run(out):
    verify('INPUTS','DATA','PREDICTIONS','RESULTS','CROSSCHECK')
    alert=pd.read_csv(HERE/'results/alerts.csv.gz')
    trace=pd.read_csv(HERE/'crosscheck/differences.csv')
    suspect=trace[trace.volume_diff|trace.price_diff]
    rows=[]
    for k,y,days in SETS:
        if k!='bn':
            continue
        b,m,valid,f,x=tape(k,y)
        f=f.copy()
        g=alert[(alert.venue==k)&(alert.year==y)]
        fx=x[PRICE].values
        valid=valid.copy()
        before=valid.copy()
        # Trace T is five-minute open. Convert to decision bar j by adding STEP.
        pos=lambda stamps:((stamps+STEP-b.t.iat[0])//STEP).to_numpy()
        bad=pos(trace.t)
        f[bad[(bad>=0)&(bad<len(b))]]=np.nan
        near=np.zeros(len(b),bool)
        direct=np.zeros(len(b),bool)
        for i in pos(suspect.t):
            if i+D<0 or i-H>=len(b):
                continue
            near[max(i-H,0):i+D+1]=True
            if i+13>=0:
                direct[max(0,i+1):i+14]=True
        valid[near[:len(valid)]]=False
        flow={lag:windows(f,lag) for lag in (1,2)}
        for day,q in g.groupby('block'):
            j=q.j.values
            train=block_fit(int(day*D),fx,flow,valid,m)
            orig=q.original.values
            row=dict(year=y,day=day,calls=len(q),disputes=sum(q.disagree),
                     window_affected=int(sum(direct[j])),nearby=int(sum(near[j])),
                     mask_changes=int(sum((before!=valid)[(day-275)*D:(day-60)*D-H])))
            for key,lag in [('main',1),('match',1),('lag10',2)]:
                available=np.isfinite(flow[lag][j]).all(1)
                idx=available&q.disagree.values
                features=fx[j[idx]]
                if key!='match':
                    features=np.column_stack((features,flow[lag][j[idx]]))
                call=orig.copy()
                call[idx]=direction(train[key],features,q.a1.values[idx])[0]
                row[key+'_changed']=int(sum(call!=q[key]))
                row[key+'_hits']=int(sum((call==q.eligible15)&q.disagree))
                row[key+'_old_hits']=int(sum((q[key]==q.eligible15)&q.disagree))
            rows.append(row)
    f=pd.DataFrame(rows)
    f.to_csv(out,index=False,mode='x')
    print(f.groupby('year').sum().drop(columns=['day']).to_string())


if __name__=='__main__':
    run(Path(sys.argv[1]))
