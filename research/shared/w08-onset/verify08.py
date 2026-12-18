"""Separate NumPy path check, replay of cooldown and accounting, and attribution."""
import argparse
from pathlib import Path
import subprocess
import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
D = 288


def read(name):
    return pd.read_csv(HERE/name,float_precision="round_trip")


def projected(b,sigma,ids,i,p):
    # Reconstruct prices instead of updating C++ log-domain state.
    c = b[:,4]
    history = c[ids[:,None]+np.arange(1,13)]
    scale = sigma[i]/sigma[ids]
    shift = np.log(history/c[ids,None])*scale[:,None]
    start = np.log(b[ids+2,1]/c[ids])*scale
    move = np.vstack((shift,-shift))
    entry = np.r_[start,-start]
    prices = np.column_stack((np.tile(c[i-23:i+1],(2048,1)),c[i]*np.exp(move)))
    weights = 1+(2*p-1)*np.sign(move[:,-1]-entry)
    for side in (1,-1):
        shock = side*(prices[:,12:]/prices[:,:-12]-1)>=.01-1e-12
        ok = np.zeros(len(prices),bool)
        for e in range(26,36):
            first = shock[:,e-12]&~shock[:,e-24:e-12].any(1)
            pre = side*(prices[:,e-11:26]/prices[:,e-12,None]-1)
            room = side*(prices[:,e]/c[i]-1)>=.0075-1e-12
            enough = side*(prices[:,e]/(c[i]*np.exp(entry))-1)>=.005-1e-12
            ok |= first & (pre<.0025-1e-12).all(1) & room & enough
        yield weights[ok].sum()/len(weights)


def schedule(frame,price=False,strict=False):
    prefix = "price_" if price else ""
    values = frame[[prefix+k for k in ("score","cut","side")]].to_numpy()
    sent,last = {},-100
    for i,(score,cut,side) in zip(frame.i,values):
        if i>=last+7 and side and (score>cut or (score==cut and not strict)):
            sent[i] = int(side)
            last = i
    return sent


def evaluate(b,sent,lo,hi):
    c = b[:,4]
    events = []
    used = set()
    for s in (-1,1):
        shocks = np.flatnonzero(s*(c[12:hi]/c[:hi-12]-1)>=.01-1e-12)+12
        for e in shocks[np.diff(shocks,prepend=-100)>12]:
            if e<lo+12:
                continue
            first = e-11+np.argmax(s*(c[e-11:e+1]/c[e-12]-1)>=.0025-1e-12)
            match = next((j for j in range(e-12,min(e-1,first))
                          if sent.get(j)==s and j not in used
                          and s*(c[e]/c[j]-1)>=.0075-1e-12
                          and s*(c[e]/b[j+2,1]-1)>=.005-1e-12),None)
            if match is not None:
                used.add(match)
            events.append((e,s,first,match))
    ev = pd.DataFrame(sorted(events),columns=["e","side","first","i"])
    ev["early"] = (ev["first"]-ev.i)*300-15>=600
    i = np.array(list(sent))
    assert i.min()>=lo and i.max()+12<hi and (np.diff(i)>6).all()
    side = np.array(list(sent.values()))
    ret = c[i+12]/b[i+2,1]-1
    # Algebraic expansion of separate entry/exit price and fee adjustments.
    net = (side*ret*(1+.0002*.0005)-.0007*(2+ret))*10000
    return ev,dict(sent=len(i),events=len(ev),hits=len(used),early=ev.early.sum(),
                   unmatched=len(i)-len(used),accuracy=(side*ret>0).mean(),net_bp=net.mean())


def main(dest):
    if not __debug__ or dest.exists():
        raise RuntimeError("Use assertions and a new output directory")
    for name in ("INPUTS.sha256","SHA256SUMS"):
        subprocess.run(["sha256sum","--quiet","-c",name],check=True,cwd=HERE)
    scores = read("results/scores.csv.gz")
    ref = read("../../ref/scores.csv")
    banks = read("../../ref/banks.csv")
    meta = read("results/calibration.csv")
    stored = read("results/Onset/events.csv")
    summary = read("results/Onset/summary.csv")
    reasons = read("../price-delivery/results/reasons.csv").query("delay_s==15")
    earlier = read("earlier/alerts.csv")
    older = read("earlier/summary.csv")
    attribution,checks = [],[]
    for k,file in [("bn","binance.bin"),("okx","okx.bin")]:
        b = np.fromfile(ROOT/file,dtype="<f8").reshape(365*D,-1)
        r2 = pd.Series(np.r_[np.nan,np.diff(np.log(b[:,4]))]**2)
        sigma = np.sqrt((r2.rolling(12).mean()+r2.rolling(D).mean())/2).to_numpy()
        frame = scores[scores.venue==k]
        for seg,part in frame.groupby("seg"):
            ids = banks[(banks.k==k)&(banks.seg==seg)].i.to_numpy()
            p = ref[(ref.k==k)&(ref.seg==seg)].set_index("i").Pricep
            cal = part[part.cal]
            budget = meta[(meta.venue==k)&(meta.seg==seg)].budget.item()
            assert len(schedule(cal,True))==budget==len(schedule(cal))
            assert len(schedule(cal,strict=True))<budget
            for _,chunk in part.groupby("cal"):
                for ix in sorted({chunk.index[0],chunk.index[-1],chunk.score.idxmax()}):
                    row = chunk.loc[ix]
                    est = list(projected(b,sigma,ids,row.i,p.at[row.i]))
                    err = max(abs(est[0]-row.up),abs(est[1]-row.down))
                    assert err<1e-12,(k,seg,ix,err)
                    checks.append(dict(venue=k,seg=seg,i=row.i,cal=row.cal,max_abs_error=err))
        recent = {}
        for name,method in (("Price","Price"),("Onset","Candidate")):
            sent = schedule(frame[~frame.cal],name=="Price")
            if name=="Onset":
                file_rows = read("results/Onset.csv").query("venue==@k")
                assert dict(zip(file_rows.t,file_rows.s))=={int(b[i,0])+300000:s for i,s in sent.items()}
            ev,counts = evaluate(b,sent,275*D,365*D)
            match = stored[(stored.venue==k)&(stored.method==method)]
            np.testing.assert_equal(ev[["e","side","first","i"]].to_numpy(),match[["e","side","first","i"]].to_numpy())
            line = summary[(summary.venue==k)&(summary.policy==method)&(summary.side==0)].iloc[0]
            for field,x in counts.items():
                np.testing.assert_allclose(line[field],x,atol=1e-10,rtol=0)
            recent[name] = ev.rename(columns={"i":name,"early":name+"_early"})
            old = earlier[(earlier.venue==k)&(earlier[name]!=0)]
            _,counts = evaluate(b,dict(zip(old.i,old[name])),95*D,275*D)
            line = older[(older.k==k)&(older.policy==name)&(older.side==0)&(older.seg==0)].iloc[0]
            for field,x in counts.items():
                np.testing.assert_allclose(line[field],x,atol=1e-10,rtol=0)
        keys = ["e","side","first"]
        joined = recent["Price"].merge(recent["Onset"],on=keys,validate="1:1")
        a = joined.merge(reasons[reasons.venue==k][keys+["reason"]],on=keys,validate="1:1")
        assert len(a)==len(joined)==len(ev)
        a["venue"] = k
        a["seg"] = 275+((a.e//D-275)//30)*30
        a["utc_open"] = pd.to_datetime(b[a.e,0],unit="ms")
        a["gain"] = a.Onset_early.astype(int)-a.Price_early.astype(int)
        a["earlier_minutes"] = 5*(a.Price-a.Onset)
        attribution.append(a)
    dest.mkdir(parents=True)
    pd.DataFrame(checks).to_csv(dest/"checks.csv",index=False)
    pd.concat(attribution).to_csv(dest/"events.csv",index=False)
    print(len(checks),"path checks, both periods reconciled")


if __name__=="__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output",type=Path,required=True)
    main(parser.parse_args().output.resolve())
