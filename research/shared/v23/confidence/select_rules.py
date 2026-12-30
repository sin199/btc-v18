"""Read the development table only. Freeze entries regardless of economic outcome."""
import argparse
from pathlib import Path
from c1_model import np,pd,METHODS,GATES,HERE,END,STEP,save,digest,fit_all,d1,D
from walk import older,base
from outcome import plans,metrics


def clock_checks(q):
    if (len(q)!=END-12*12 or int(q.t.iat[0])!=d1.START-END*STEP+STEP
            or (q.t+12*STEP>d1.START).any() or (q.fit_end>=q.t).any()
            or not q.t.is_monotonic_increasing or not q.t.is_unique):
        raise ValueError('unexpected development clock')


def screen(q,model,h):
    side=q['g2_'+str(h)].values
    score=q[model+'_'+str(h)].values
    rank=q[model+'_bin'+str(h)].values
    return (rank>=3)&(side*score>0)


def choose(q,destination):
    clock_checks(q)
    split=int(q.t.iat[0])+END*STEP//2
    directions=[]
    for m in METHODS:
        take=screen(q,m,30)
        hit=q.g2_30.values==q.y_30.values
        first=q.t.values<split
        a,b=take&first,take&~first
        long=int((take&(q.g2_30.values>0)).sum())
        eligible=bool(min(a.sum(),b.sum())>=1000 and min(long,take.sum()-long)>=200 and take.mean()>=.03)
        directions.append(dict(method=m,n=int(take.sum()),long=long,short=int(take.sum()-long),
            hits=int(hit[take].sum()),rate=float(hit[take].mean()),n1=int(a.sum()),n2=int(b.sum()),
            rate1=float(hit[a].mean()),rate2=float(hit[b].mean()),eligible=eligible))
    winner=max((r for r in directions if r['eligible']),
        key=lambda r:(min(r['rate1'],r['rate2']),r['rate'],r['n']),default=None)
    chosen=winner['method'] if winner else 'path'
    entries=[]
    hist=older()
    for gate in GATES:
        path=plans(hist,q,chosen,gate)
        left,right=metrics(path[path.t<split]),metrics(path[path.t>=split])
        r=metrics(path)
        ok=(r['fills']>=100 and min(r['long'],r['short'])>=20
            and min(left['fills'],right['fills'])>=30)
        entries.append(dict(gate=gate,**r,n1=left['fills'],n2=right['fills'],
            net1=left['net'],net2=right['net'],eligible=ok))
    pick=max((r for r in entries if r['eligible']),
        key=lambda r:(min(r['net1'],r['net2']),r['net'],r['fills']),default=None)
    gate=pick['gate'] if pick else 'p90'
    destination.mkdir(parents=True,exist_ok=False)
    pd.DataFrame(directions).to_csv(destination/'directions.csv',index=False,float_format='%.9f')
    pd.DataFrame(entries).to_csv(destination/'entries.csv',index=False,float_format='%.9f')
    record=dict(method=chosen,gate=gate,method_fallback=winner is None,gate_fallback=pick is None,
                end=d1.START,development_rows=len(q),halves_split=split)
    save(destination/'selection.json',record)
    print(record,flush=True)
    return record


def freeze(files,selection):
    for venue in ('okx','bn'):
        model=fit_all(base(venue),venue)[selection['method']]
        model.update(gate=selection['gate'])
        save(files/(venue+'.json'),model)
    save(files/'checksums.json',{p.name:digest(p) for p in sorted(files.iterdir())
        if p.name!='checksums.json'})


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('folder',type=Path)
    p.add_argument('out',type=Path)
    args=p.parse_args()
    frame=pd.read_csv(args.folder/'okx-development.csv.gz',float_precision='round_trip')
    selection=choose(frame,args.out)
    freeze(args.out,selection)
