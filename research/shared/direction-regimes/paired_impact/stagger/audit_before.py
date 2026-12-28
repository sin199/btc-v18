"""Check the last-quiet and before-surge reference from the full UTC candles, independent of context.py."""
from collections import Counter,defaultdict
from pathlib import Path
import json
import sys
import numpy as np
from onset_clock.features import matrix
from ..base import OLD,inputs
from ..independent import HOME,demand,output,read,same

HERE = HOME/"stagger"


def run(folder,out):
    p,s = inputs(folder)
    models = json.loads((OLD/"locked/models.json").read_text())
    names = models["features"]
    raw = {int(r["t"]):r for r in read(HERE/"locked/selected.csv")}
    refs = {int(r["t"]):r for r in read(HERE/"before/earlier.csv.gz")}
    demand(raw.keys()==refs.keys(),"votes")
    totals,clip = defaultdict(Counter),defaultdict(Counter)
    for period in models["fits"]:
        times = [k for k,r in raw.items() if int(r["block"])==period["block"]]
        if not times:
            continue
        z = period["full"]
        idx = (np.array(times)-1638316800000)//60000
        x = matrix(p,s,idx)
        flags = (x<np.asarray(z["mean"])-4*np.array(z["sd"]))|(x>np.asarray(z["mean"])+4*np.array(z["sd"]))
        for j,t in enumerate(times):
            r = raw[t]
            w,c = r["window"],r["clock"]
            i = int(idx[j])
            clip[w,c].update(dict(zip(names,flags[j].astype(int),strict=True)))
            if c=="K":
                prior = i-1
            else:
                for step in range(1,6):
                    anchor = i-step
                    recent = p[anchor-10:anchor+1]
                    if (p[anchor-60:anchor+1,4]<=0).any() or (s[anchor-62:anchor-1,4]<=0).any():
                        continue
                    tight = recent[:,1].max()*500<=recent[:,2].min()*501
                    def shock(k):
                        return p[k,6]*30>=2*sum(p[k-30:k,6])
                    if (c=="L" and tight) or (c=="R" and not tight and shock(anchor) and not shock(anchor-1)):
                        break
                else:
                    raise ValueError("missing first event")
                demand(step==int(r["distance"]),"not the most recent")
                prior = anchor if c=="L" else anchor-1
            base = int(p[prior,3])
            width = (base+499)//500
            up = any(p[a,1]>=base+width for a in range(prior+1,i+1))
            dn = any(p[a,2]<=base-width for a in range(prior+1,i+1))
            last = int(p[i,3])
            sign = int(last>=base+width)-int(last<=base-width)
            aligned = sign*int(r["direction"])
            fields = dict(clipped=flags[j].any(),pre_up=up,pre_down=dn,at_decision=up or dn,
                          above_at_close=sign==1,below_at_close=sign==-1,
                          same_at_close=aligned==1,opposite_at_close=aligned==-1)
            item = refs[t]
            for f,v in dict(fields,d=r["direction"],prior=base,close=last,age_min=i-prior).items():
                same((t,f),item[f],v)
            totals[w,c].update(n=1,**{k:int(v) for k,v in fields.items()})
    for name,groups in [("before",totals),("clipped",clip)]:
        for row in read(HERE/"before"/(name+".csv")):
            count = groups.pop((row["window"],row["clock"]))
            for k in row.keys()-{"window","clock"}:
                same(k,row[k],count[k])
        demand(not groups,"missing group")
    output(dict(verified=len(raw),features=len(raw)*len(names),mismatches=0),out)


if __name__=="__main__":
    run(*map(Path,sys.argv[1:]))
