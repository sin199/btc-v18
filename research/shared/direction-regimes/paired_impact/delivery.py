"""Receipt sensitivity on locked signals. A second is a timing scenario, not an additional alert."""
from pathlib import Path
from hashlib import sha256
import gzip
import sys
import numpy as np
import pandas as pd
from onset_clock.tape import items as old_items
from onset_clock.measurement import cash
from premium.tape import read,seconds
from .base import HERE,OLD,START,M,check,inputs,dump,save,previous
from .stagger.decode import items as new_items
from .audit_model import verify

C = ["entry","entry_ms","end","end_ms","pre_sec","hit_sec","first_side"]
OFF = np.arange(180,361)
WATCH = ["first","right","early","positive","stress_positive"]
COST = ["gross_bp","funding_bp","net_bp","stress_bp","boundary_net_bp"]


def roster():
    verify("STAGGER","LOCK")
    f = pd.read_csv(HERE/"stagger/locked/selected.csv",usecols=["window","clock","t","direction"])
    votes = pd.read_csv(HERE/"locked/votes.csv.gz")
    a = votes[votes.clock=="K"].set_index("t")
    k = f[f.clock=="K"].set_index("t")
    check(k.direction.equals(a.O),"K roster")
    f["X"] = f.t.map(a.X).fillna(0).astype(int)
    check(f.t.is_monotonic_increasing and f.t.is_unique,"time index")
    return f


def windows(cache,times,days):
    sec = times//1000
    used = np.zeros((len(times),2220),bool)
    buf = np.empty((len(times),2220,5),dtype=np.int64)
    for item in days:
        z = pd.Timestamp(item[0],tz="UTC").value//10**9+seconds(item[3])
        st,en = sec.searchsorted([z[0]-2219,z[-1]+1])
        if st==en:
            continue
        a,_ = read(cache,item)
        for n in range(st,en):
            start,stop = z.searchsorted([sec[n],sec[n]+2220])
            pos = z[start:stop]-sec[n]
            check(not used[n,pos].any(),"duplicate seconds")
            buf[n,pos] = a[start:stop][:,[0,1,2,3,7]]
            used[n,pos] = True
    check(used.all(),"uncovered seconds")
    return buf


def opening(a,h):
    # Select the first nonempty second in a ten-second search. Do not wait for the desired side.
    block = np.lib.stride_tricks.sliding_window_view(a[:,180+h:370+h,0],10,axis=1)
    live = block>0
    pos = live.argmax(axis=-1)+OFF+h
    pt = a[np.arange(len(a))[:,None],pos,:2]
    return np.where(live.any(axis=2)[:,:,None],pt,0)


def observe(a,prev):
    n = len(a)
    out = np.zeros((n,len(OFF),7),dtype=np.int64)
    for k,h in ((0,0),(2,1800)):
        pt = opening(a,h)
        out[:,:,k] = pt[:,:,1]
        out[:,:,k+1] = pt[:,:,0]
    price = out[:,:,0]
    hi,lo,live = a[:,:,2]*500,a[:,:,3]*500,a[:,:,4]>0
    prev_hit = ((hi[:,:360]>=prev[:,None]*501)|(lo[:,:360]<=prev[:,None]*499))&live[:,:360]
    pre = np.where(prev_hit.any(1),prev_hit.argmax(1),360)
    out[:,:,4] = np.where(pre[:,None]<OFF,pre[:,None],-1)
    def slab(x):
        return np.lib.stride_tricks.sliding_window_view(x[:,180:2160],1800,axis=1)
    active = slab(live)&(price[:,:,None]>0)
    plus = (slab(hi)>=price[:,:,None]*501)&active
    minus = (slab(lo)<=price[:,:,None]*499)&active
    up = np.where(plus.any(2),plus.argmax(2),1800)
    dn = np.where(minus.any(2),minus.argmax(2),1800)
    out[:,:,5] = np.where((up==1800)&(dn==1800),-1,np.minimum(up,dn))
    out[:,:,6] = np.sign(dn-up)
    return out


def extract(old,new,minutes,prices,dest):
    previous("market/quotes.csv.gz","days.csv","tape.csv")
    book,_ = inputs(minutes)
    f = roster()
    out = np.zeros((len(f),len(OFF),len(C)),dtype=np.int64)
    for k,cache,items,source in [(True,old,old_items,OLD/"market"),(False,new,new_items,prices)]:
        idx = np.flatnonzero(f.clock.eq("K").to_numpy()==k)
        t = f.t.to_numpy()[idx]
        raw = windows(cache,t,items())
        prev = book[(t-START)//M-1,3]
        for i in range(0,len(idx),24):
            out[idx[i:i+24]] = observe(raw[i:i+24],prev[i:i+24])
        del raw
        q = pd.read_csv(source/"quotes.csv.gz").set_index(["t","lag"])
        for lag in [180,210,270,360]:
            truth = q.xs(lag,level="lag").loc[t,C].to_numpy()
            check(np.array_equal(out[idx,lag-180],truth),("prior marks",lag))
    dest.mkdir(parents=True,exist_ok=False)
    meta = dict(columns=C,schedule_sha256=sha256(f.t.to_numpy().tobytes()).hexdigest(),
                sha256=sha256(out.tobytes()).hexdigest(),shape=list(out.shape),
                missing=int(((out[:,:,0]==0)|(out[:,:,2]==0)).sum()))
    with gzip.GzipFile(filename=str(dest/"marks.npy.gz"),mode="xb",compresslevel=6,mtime=0) as file:
        np.save(file,out,allow_pickle=False)
    dump(meta,dest/"info.json")
    print(meta)


def read_marks(source,f):
    import json
    meta = json.loads((source/"info.json").read_text())
    with gzip.open(source/"marks.npy.gz","rb") as fz:
        q = np.load(fz,allow_pickle=False)
    check(q.shape==(len(f),181,7) and meta["columns"]==C and
          sha256(f.t.to_numpy().tobytes()).hexdigest()==meta["schedule_sha256"] and
          sha256(q.tobytes()).hexdigest()==meta["sha256"],"marks metadata")
    return q


def measure(a,d):
    x,u,y,v,pre,h,s = np.moveaxis(a,2,0)
    sign = np.broadcast_to(d[:,None],x.shape)
    fee = cash(*[z.ravel() for z in (x,y,u,v,sign)])
    values = {name:item.reshape(x.shape) for name,item in fee.items()}
    first = (s*sign==1)&(x>0)
    correct = (sign*(y-x)>0)&values["priced"]
    values.update(first=first,right=correct,early=first&correct&(h>=300)&(pre<0)&(h<1800),
                  first_wrong=(s*sign==-1)&(x>0),pre_move=pre>=0,first_fast=(h>=0)&(h<300),
                  no_touch=(h<0)&(x>0),tie=(h>=0)&(s==0),no_entry=x==0,
                  flat=(x==y)&values["priced"],missing=~values["priced"])
    check(np.all(sum(values[k].astype(int) for k in
          ("first","first_wrong","tie","no_touch","no_entry"))==1),"first event partition")
    return values


def run(source,dest):
    f = roster()
    previous("settlements.csv")
    data = read_marks(source,f)
    curve,by_alert,summary = [],[],[]
    for arm in ["K","X","L","R"]:
        for phase in ("primary","recent"):
            idx = f.index[(f.window==phase)&(f.clock==("K" if arm=="X" else arm))]
            alerts = f.loc[idx]
            d = alerts["X" if arm=="X" else "direction"].to_numpy()
            check((np.abs(d)==1).all(),"direction")
            values = measure(data[idx],d)
            track = dict(t=alerts.t.to_numpy(),window=phase,method=arm,d=d)
            for key in WATCH:
                z = values[key]
                track[key+"_n"] = z.sum(1)
                track[key+"_ends"] = z[:,0]&z[:,-1]
            by_alert.append(pd.DataFrame(track))
            for label,ok in [("all",np.ones(len(d),bool)),("long",d==1),("short",d==-1)]:
                desc = dict(window=phase,method=arm,group=label,n=int(ok.sum()))
                group = {}
                for key,val in values.items():
                    group[key] = np.nanmean(val[ok],axis=0) if key in COST else val[ok].sum(0)
                curve.append(pd.DataFrame(dict(**desc,lag=OFF,wait=OFF-(90 if arm=="X" else 60),**group)))
                counts = dict(desc)
                for key in WATCH:
                    how_many = track[key+"_n"][ok]
                    both = track[key+"_ends"][ok]
                    counts[key+"_ends"] = both.sum()
                    counts[key+"_all"] = (how_many==181).sum()
                    counts[key+"_none"] = (how_many==0).sum()
                    counts[key+"_unstable"] = (both&(how_many<181)).sum()
                summary.append(counts)
    dest.mkdir(exist_ok=False,parents=True)
    save(pd.concat(curve,ignore_index=True),dest/"curve.csv.gz")
    save(pd.concat(by_alert,ignore_index=True),dest/"individual.csv.gz")
    save(pd.DataFrame(summary),dest/"stable.csv")
    print(pd.DataFrame(summary).query("group=='all'").iloc[:,:16].to_string(index=False))


if __name__=="__main__":
    {"extract":extract,"score":run}[sys.argv[1]](*map(Path,sys.argv[2:]))
