"""V22-08 independent audit for this fixed archive. No fitted or scoring module imports."""
import csv
import gzip
from hashlib import sha256
import json
from math import cos, exp, isclose, log, pi, sin, sqrt
from pathlib import Path
import sys
from urllib.parse import parse_qs,urlsplit

import numpy as np

from collect import START,TEST,END,F,H,M,DAY


def read(path):
    with (gzip.open if path.suffix==".gz" else open)(path,"rt") as f:
        yield from csv.DictReader(f)


def equal(x,y):
    if y is None:
        assert x=="", (x,y)
    else:
        assert isclose(float(x),float(y),rel_tol=1e-9,abs_tol=1e-8),(x,y)


def audit_market(archive,inputs):
    prices = {}
    minutes = {}
    requested = set()
    with gzip.open(archive) as f:
        for line in f:
            packet = json.loads(line)
            u = urlsplit(packet["url"])
            query = parse_qs(u.query)
            assert (u.scheme,u.hostname,u.path)==("https","www.okx.com","/api/v5/market/history-candles")
            assert query["instId"] == ["BTC-USDT-SWAP"]
            assert packet["status"]==200 and packet["exit"]==0
            assert sha256(packet["body"].encode()).hexdigest()==packet["sha256"]
            step = {"1m":M,"5m":F}[query["bar"][0]]
            store = minutes if step==M else prices
            stop = int(query["after"][0])
            begin = stop-int(query["limit"][0])*step
            if step==M:
                requested.add(begin)
            for x in json.loads(packet["body"])["data"]:
                t = int(x[0])
                assert t not in store and t%step==0 and begin<=t<stop
                assert len(x)==9 and x[-1]=="1"
                values = tuple(map(float,x[1:8]))
                o,h,l,c,n,v,q = values
                assert 0<l<=min(o,c)<=max(o,c)<=h
                store[t] = values if min(n,v,q)>0 else None
    bad = {t for t in range(START,END,F) if not prices.get(t)}
    masked = {START+i*DAY+(i%6)*4*H for i in range((END-START)//DAY)}
    assert requested == masked | {t-t%(4*H) for t in bad}
    assert {int(x["open_ms"]) for x in read(inputs/"repairs.csv")}==bad
    # On this particular archive no bad five-minute interval has all five
    # positive-volume minutes. Never accept an imputed outcome.
    assert all(not all(minutes.get(t+j*M) for j in range(5)) for t in bad)
    arr = np.load(inputs/"bars.npy",allow_pickle=False)
    assert len(arr)==(END-START)//F
    for i,bar in enumerate(arr):
        t = START+i*F
        if t in bad:
            assert np.isnan(bar).all()
        else:
            assert tuple(bar)==prices[t]
    remaining = {t+k*F for t in masked for k in range(48)}-bad
    for z in read(inputs/"masked.csv.gz"):
        t = int(z["open_ms"])
        remaining.remove(t)
        subset = [minutes.get(t+k*M) for k in range(5)]
        equal(z["reconstructed"],all(subset))
        if all(subset):
            agg = (subset[0][0],max(x[1] for x in subset),min(x[2] for x in subset),subset[-1][3])
            equal(z["ohlc_equal"],agg==prices[t][:4])
            equal(z["btc_delta"],sum(x[5] for x in subset)-prices[t][5])
    assert not remaining
    return prices


def features(t,bars):
    x = [bars.get(t-j*F) for j in range(1,289)]
    day = [z for z in x if z]
    if not all(x[:12]) or len(day)<274:
        return None
    def rms(seq):
        return sqrt(sum((log(a[3]/a[0])*10000)**2 for a in seq)/len(seq))
    r1,r2 = rms(x[:12]),rms(day)
    scale = max(1,sqrt(3*r1*r1+3*r2*r2))
    c = x[0][3]
    f = [log(c/x[n-1][0])*10000/scale for n in (1,3,6,12)]
    for n in (1,3,6,12):
        top = max(a[1] for a in x[:n])
        bottom = min(a[2] for a in x[:n])
        f.append(2*(c-bottom)/(top-bottom)-1 if top>bottom else 0)
    volume = sum(a[5] for a in day)/len(day)
    length = sum(abs(a[3]-a[0]) for a in x[:12])
    angle = ((t%DAY)/DAY)*2*pi
    f.extend((log(scale),log(max(r1,1)/max(r2,1)),log(x[0][5]/volume),
              log(sum(a[5] for a in x[:12])/12/volume),
              (c-x[11][0])/length if length else 0,sin(angle),cos(angle)))
    return [scale,*f]


def realized(prices,t,side=1,lag=5):
    left = prices.get(t+lag*M)
    right = prices.get(t+(lag+25)*M)
    if not left or not right:
        return None
    p,q = left[0],right[3]
    gross = side*10000*(q-p)/p
    return p,q,gross,(side*(q-p)*10000-7*(p+q))/p,(side*(q-p)*10000-15*(p+q))/p


def check_fit(m,prices,states):
    train = []
    for t in range(m["train_start"],m["cal_start"],H):
        obs = realized(prices,t)
        if states[t] and obs:
            train.append((t,*states[t],obs[2]))
    assert len(train)==m["fit_n"] and len(train)>=.9*84*24
    assert train[-1][0]+35*M==m["last_label"] < m["cal_start"]
    mat = np.array(train)
    x,g,v = mat[:,2:-1],mat[:,-1],mat[:,1]
    mu,sd = x.mean(0),x.std(0)
    sd[sd==0] = 1
    np.testing.assert_allclose(mu,m["mu"],atol=1e-10)
    np.testing.assert_allclose(sd,m["sd"],atol=1e-10)
    z = np.column_stack((np.ones(len(x)),np.clip((x-mu)/sd,-5,5)))
    up = np.where(g>0,1,np.where(g<0,0,.5))
    a,b,c = np.asarray(m["coef"])
    residuals = [(1/(1+np.exp(-z@a))-up)/len(z),
                 up*(z@b-np.abs(g)/v)/up.sum(),
                 (1-up)*(z@c-np.abs(g)/v)/(1-up).sum()]
    gradients = []
    for beta,errors in zip([a,b,c],residuals):
        d = errors@z
        d[1:] += beta[1:]/10
        gradients.append(float(abs(d).max()))
    assert max(gradients)<1e-8
    def predict(t):
        if states[t] is None:
            return None
        scale,*row = states[t]
        design = [1]+[min(5,max(-5,(u-v)/w)) for u,v,w in zip(row,mu,sd)]
        logit,rise,fall = [sum(p*q for p,q in zip(vector,design)) for vector in (a,b,c)]
        p = 1/(1+exp(-logit))
        u,d = max(rise,0)*scale,max(fall,0)*scale
        sign = 1 if p>=.5 else -1
        sym = abs(p-.5)*(u+d)
        score = sym+sign*(u-d)/2
        return p,u,d,sign,abs(2*p-1),sym,score,14+.0007*sign*score
    score = [predict(t) for t in range(m["cal_start"],m["start"],H) if states[t]]
    assert len(score)==m["cal_n"] and len(score)>=.9*28*24
    cut = []
    for j in (4,5,6):
        ordered = sorted(r[j] for r in score)
        whole,rem = divmod((len(ordered)-1)*3,4)
        cut.append((ordered[whole]*(4-rem)+ordered[whole+1]*rem)/4)
    np.testing.assert_allclose(cut,m["cutoff"],atol=1e-9)
    return predict,cut,max(gradients)


def decisions(prices,frozen):
    states = {t:features(t,prices) for t in range(START+DAY,END,H)}
    models = json.loads((frozen/"models.json").read_text())
    predictions = iter(read(frozen/"predictions.csv.gz"))
    choices = iter(read(frozen/"choices.csv"))
    output,checks = {},[]
    assert len(models)==12
    for i,m in enumerate(models):
        t0 = TEST+28*DAY*i
        assert (m["fold"],m["train_start"],m["cal_start"],m["start"])==(i,t0-112*DAY,t0-28*DAY,t0)
        predict,cut,residual = check_fit(m,prices,states)
        for block in range(t0,t0+28*DAY,4*H):
            # Streaming comparison: scores and fallbacks only use the prefix so far.
            chosen = {}
            for t in range(block,block+4*H,H):
                rec = next(predictions)
                assert int(rec["T"])==t and int(rec["fold"])==i
                z = predict(t)
                if z is None:
                    assert all(not v for v in list(rec.values())[2:])
                    continue
                for v,y in zip(list(rec.values())[2:],states[t]+list(z),strict=True):
                    equal(v,y)
                for j,name in enumerate("PSJ"):
                    if name not in chosen and (z[j+4]>=cut[j] or t==block+3*H):
                        chosen[name] = t,z[3],int(z[j+4]<cut[j])
                        if name=="J":
                            chosen["plus"] = int(z[6]>z[7])
            row = next(choices)
            assert int(row["block"])==block and int(row["fold"])==i
            for arm in "PSJ":
                for suf,y in zip(("","_s","_forced"),chosen.get(arm,[None]*3)):
                    equal(row[arm+suf],y)
            equal(row["plus"],chosen.get("plus"))
            output[block] = chosen
        checks.append((i,len([s for s in range(t0,t0+28*DAY,H) if states[s]]),residual))
    assert next(predictions,None) is next(choices,None) is None
    return output,checks


def settlement(prices,choices,checks,folder,segment):
    block0 = TEST+(168*DAY if segment=="B" else 0)
    grid = range(block0,block0+168*DAY,4*H)
    arms = ("P","S","J","plus")
    ledger = iter(read(folder/"ledger.csv"))
    net = np.full((1008,4),np.nan)
    sel = np.full((1008,4),-1)
    direction = np.zeros((1008,4))
    gross = np.full((1008,4),np.nan)
    lagged = np.full((1008,4),np.nan)
    active = np.zeros((1008,4),bool)
    for i,start in enumerate(grid):
        chosen = choices[start]
        for k,key in enumerate(arms):
            r = next(ledger)
            assert int(r["block"])==start and r["arm"]==key
            name = "J" if key=="plus" else key
            if name not in chosen:
                assert r["state"]=="missing" and r["net"]==""
                continue
            t,s,fallback = chosen[name]
            assert (int(r["T"]),int(r["side"]),int(r["forced"]))==(t,s,fallback)
            sel[i,k],direction[i,k] = t,s
            if key=="plus" and not chosen["plus"]:
                assert r["state"]=="abstain"
                equal(r["net"],0)
                net[i,k] = 0
                continue
            active[i,k] = True
            x = realized(prices,t,s)
            late = realized(prices,t,s,10)
            if x is not None:
                assert r["state"]=="priced"
                for field,value in zip(("entry","close","gross","net","pressure"),x):
                    equal(r[field],value)
                net[i,k],gross[i,k] = x[3],x[2]
            else:
                assert r["state"]=="unpriced" and r["net"]==""
            equal(r["late_net"],None if late is None else late[3])
            if late:
                lagged[i,k] = late[3]
    assert next(ledger,None) is None
    common = np.isfinite(net[:,:3]).all(1)
    plus = active[:,3] & np.isfinite(net[:,3])
    for i,row in enumerate(read(folder/"summary.csv")):
        keep = common if i<3 else plus
        equal(row["selected"],active[:,i].sum())
        equal(row["evaluated"],keep.sum())
        equal(row["long"],(direction[keep,i]>0).sum())
        equal(row["right"],(gross[keep,i]>0).sum())
        equal(row["positive_net"],(net[keep,i]>0).sum())
        if keep.any():
            equal(row["gross"],gross[keep,i].mean())
            equal(row["net"],net[keep,i].mean())
            equal(row["late_net"],np.nanmean(lagged[keep,i]))
            equal(row["break_even_per_side"],gross[keep,i].sum()*7/(gross[keep,i]-net[keep,i]).sum())

    idx = np.random.default_rng(22081 if segment=="A" else 22082).integers(168,size=(10000,24))
    days = (idx.repeat(7,axis=1)+np.arange(168)%7)%168
    tally = sum(c[1] for c in (checks[:6] if segment=="A" else checks[6:]))
    for j,row in enumerate(read(folder/"tests.csv")):
        sample = (np.where(common,net[:,2]-net[:,j],np.nan) if j<2 else net[:,3])
        count = int((common & (sel[:,2]!=sel[:,j])).sum() if j<2 else plus.sum())
        equal(row["blocks"],np.isfinite(sample).sum())
        equal(row["changed_or_active"],count)
        equal(row["mean_bp"],np.nanmean(sample))
        d = sample.reshape(-1,6)
        replicates = np.nansum(d,axis=1)[days].sum(axis=1)/np.isfinite(d).sum(axis=1)[days].sum(axis=1)
        lo,hi = np.percentile(replicates,[100/240,23900/240])
        equal(row["low"],lo)
        equal(row["high"],hi)
        enough = (count>=(100 if j<2 else 50) and np.isfinite(sample).sum()>=.98*1008
                  and tally>=.95*4032 and np.isfinite(replicates).sum()>=9900)
        good = lo>0
        if j==2:
            keep = np.arange(168)!=np.argmax(np.nansum(d,axis=1))
            equal(row["without_best_day"],np.nanmean(d[keep]))
            alt = lagged[plus,3]
            good &= np.nanmean(d[keep])>0 and np.isfinite(alt).sum()>=.98*count and np.nanmean(alt)>0
        assert row["verdict"]==("INSUFFICIENT" if not enough else "PASS" if good else "FAIL")
    print(segment,"common blocks",common.sum(),"active plus",plus.sum(),"verified three tests")


def main(archive,inputs,frozen,results):
    assert __debug__
    prices = audit_market(archive,inputs)
    data,checks = decisions(prices,frozen)
    assert len(data)==2016
    for period in ("A","B"):
        settlement(prices,data,checks,results/period,period)
    print(len(checks),"fits, max abs gradient",max(z[2] for z in checks))


if __name__=="__main__":
    main(*map(Path,sys.argv[1:]))
