"""Fixed calendar, causal features, training and decision-only replay. No test quotes."""
from collections import deque
from hashlib import sha256
from pathlib import Path
import sys

import numpy as np
import pandas as pd

from onset_clock import features
from onset_clock.predict import estimate, points
from .base import M,DAY,DATES,SPANS,START,OLD,HERE,check,verify,inputs,previous,dump,save
from .index import read

GAP=["dev60","d5","d15"]
COLUMNS=features.COLUMNS+["spot_"+n for n in GAP]+["index_"+n for n in GAP]
BWIDTH=len(COLUMNS)-3
SLIDE=np.lib.stride_tricks.sliding_window_view


def calendar():
    previous("locked/selected.csv")
    x=pd.read_csv(OLD/"locked/selected.csv")
    x=x[x.clock.isin(["K","C","V"])].sort_values(["t","clock"])
    check(x.groupby("t").direction.nunique().eq(1).all(),"direction conflict")
    table=x.groupby("t",as_index=False).agg(window=("window","first"),old=("direction","first"),
                                            sources=("clock","".join))
    gate=[]
    next_free=0
    for t in table.t:
        if t>=next_free:
            next_free=t+60*M
            gate.append(1)
        else:
            gate.append(0)
    table["keep"]=gate
    check(table.groupby("window").size().to_dict()==dict(primary=1641,recent=298),"unique calls")
    check(table.groupby("window").keep.sum().to_dict()==dict(primary=1451,recent=250),"calendar")
    return table


def basis(p,reference,ix,delay,multiplier):
    """p uses cents. The reference is in cents or 1e-8 USDT. Missing reference returns NaNs."""
    z=ix-delay
    eligible=z>=60
    out=np.full((len(ix),3),np.nan)
    valid=reference>0
    g=np.full(len(p),np.nan)
    g[valid]=10000*(p[valid,3]*multiplier/reference[valid]-1)
    z=z[eligible]
    avg=np.concatenate([SLIDE(g,60)[pos-60].mean(axis=1) for pos in np.array_split(z,16)])
    out[eligible]=np.column_stack([g[z]-avg,g[z]-g[z-5],g[z]-g[z-15]])
    return out


def labels(p,i):
    """Call only on a past prefix. The two labels are not complements."""
    check(len(i)>0 and min(i)>=0 and max(i)+37<=len(p),"training must end inside the past")
    complete=SLIDE(p[:,4],37)[i].min(axis=1)>0
    answer=np.zeros(len(i),dtype=np.int8)
    for chunk in np.array_split(np.flatnonzero(complete),16):
        side=np.zeros((2,len(chunk)),dtype=np.int8)
        for a,lag in enumerate((3,6)):
            j=i[chunk]+lag
            price=p[j,0]
            up=SLIDE(p[:,1],30)[j]*500 >= 501*price[:,None]
            dn=SLIDE(p[:,2],30)[j]*500 <= 499*price[:,None]
            first_up=np.where(up.any(axis=1),up.argmax(axis=1),30)
            first_dn=np.where(dn.any(axis=1),dn.argmax(axis=1),30)
            delta=p[j+30,0]-price
            side[a]=np.where((delta>0)&(first_up<first_dn),1,
                             np.where((delta<0)&(first_dn<first_up),-1,0))
        answer[chunk]=np.where(side[0]==side[1],side[0],0)
    return complete,answer


def select(scores,available):
    """Record all nonzero historical scores. Neither rejects nor month boundaries reset history."""
    history={1:deque(maxlen=120),-1:deque(maxlen=120)}
    rows=[]
    for value,ok in zip(scores,available,strict=True):
        if not ok or not value:
            rows.append((0,0,0,"missing" if not ok else "tie",0))
            continue
        d=1 if value>0 else -1
        pool=history[d]
        n=len(pool)
        ge=sum(r>=abs(value) for r in pool)
        sent=n<20 or ge*2<n
        rows.append((d,n,ge,("warm" if n<20 else "send") if sent else "rank",d if sent else 0))
        pool.append(abs(value))
    return pd.DataFrame(rows,columns=["raw","prior","ge","reason","sent"])


def encode(ix,y):
    values=np.column_stack([ix,y]).astype("<i8",copy=False)
    return sha256(values.tobytes(order="C")).hexdigest()


def fit_model(x,available,ix,times,active,targets,calendar_pos,late,output):
    blocks=[]
    weights=[]
    calendar_t=times[calendar_pos]
    for tag in ("X","B","D"):
        output[tag+"_score"]=0
    output["block"]=0
    for start,stop in zip(DATES[:-1],DATES[1:],strict=True):
        cutoff=start-DAY
        ids=np.flatnonzero((times+37*M<=cutoff)&active&available)
        test=np.flatnonzero((calendar_t>=start)&(calendar_t<stop))
        check(len(ids) and len(test) and times[ids[-1]]+37*M<=cutoff,"training order")
        y=targets[ids]
        params={k:estimate(x[ids,:n],y==1,y==-1) for k,n in (("B",BWIDTH),("X",len(COLUMNS)))}
        blocks.append(dict(start=start,stop=stop,cutoff=cutoff,first=int(times[ids[0]]),
                           last=int(times[ids[-1]]),gap_min=int((start-times[ids[-1]])//M-37),
                           n=len(ids),up=int((y==1).sum()),down=int((y==-1).sum()),
                           slots=len(test),labels_sha=encode(ix[ids],y)))
        weights.append(dict(start=start,**params))
        output.loc[test,"block"]=start
        for model in ("B","X","D"):
            f=x[calendar_pos[test]].copy()
            if model=="D":
                f[:,-3:]=late[test]
            if model=="B":
                f=f[:,:BWIDTH]
            pos=np.isfinite(f).all(axis=1)
            output.loc[test[pos],model+"_score"]=points(f[pos],params["B" if model=="B" else "X"])
    check((output.block>0).all(),"block assignments")
    return pd.DataFrame(blocks),weights


def run(folder,index,extra,dest):
    verify("DESIGN","INPUT","DAILY_CHECK")
    check(extra in ("original","repaired") and not dest.exists(),"new run")
    p,s=inputs(folder)
    ref=read(index,HERE/("index-source" if extra=="original" else "day-check"))
    table=calendar()
    keep=table[table.keep==1].drop(columns="keep").reset_index(drop=True)
    candidates,counts=features.candidate(p,s)
    t=candidates.t.to_numpy()
    ix=candidates.i.to_numpy()
    where=np.searchsorted(t,keep.t)
    check(np.array_equal(t[where],keep.t),"upstream membership")
    base=features.matrix(p,s,ix)
    cash=basis(p,s[:,3],ix,2,1)
    check(np.isfinite(cash).all(),"cash inputs")
    gap=basis(p,ref,ix,2,1000000)
    late=basis(p,ref,ix[where],5,1000000)
    stack=np.column_stack((base,cash,gap))
    ok=np.isfinite(stack).all(axis=1)
    final_cut=(DATES[-2]-DAY-START)//M
    history=np.flatnonzero(ix+37<=final_cut)
    active=np.zeros(len(t),dtype=bool)
    y=np.zeros(len(t),dtype=np.int8)
    active[history],y[history]=labels(p[:final_cut],ix[history])
    blocks,params=fit_model(stack,ok,ix,t,active,y,where,late,keep)
    keep["X_ok"]=ok[where].astype(int)
    keep["D_ok"]=np.isfinite(late).all(axis=1).astype(int)
    keep["B_ok"]=1
    for model in ("X","B","D"):
        decisions=select(keep[model+"_score"].tolist(),keep[model+"_ok"].tolist())
        keep=pd.concat([keep,decisions.add_prefix(model+"_")],axis=1)
    keep["trend15"]=np.sign(base[where,2]).astype(int)
    keep["fade15"]=-keep.trend15
    keep["fade60"]=-np.sign(base[where,3]).astype(int)
    keep["repair"]=-np.sign(np.nan_to_num(gap[where,0])).astype(int)
    viewing=pd.DataFrame(stack[where],columns=COLUMNS)
    viewing.insert(0,"t",keep.t)
    for j,name in enumerate(GAP):
        viewing["delay_"+name]=late[:,j]
    dest.mkdir()
    save(table,dest/"calendar.csv")
    save(keep,dest/"calls.csv")
    save(viewing,dest/"features.csv.gz")
    save(blocks,dest/"training.csv")
    dump(dict(source=extra,fields=COLUMNS,parameters=params),dest/"models.json")
    meta=dict(source=extra,slots=len(keep),trained_candidates=len(history),
              dropped_activity=int((~active[history]).sum()),
              dropped_index=int((~ok[history]&active[history]).sum()),base_grid=counts)
    dump(meta,dest/"facts.json")
    print(meta)
    for name in ("X","B","D"):
        print(name,keep.groupby(["window",name+"_reason"]).size().to_dict())


if __name__=="__main__":
    run(Path(sys.argv[1]),Path(sys.argv[2]),sys.argv[3],Path(sys.argv[4]))
