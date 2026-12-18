"""V21 trend attribution. No order interfaces, no parameter selection."""
from argparse import ArgumentParser
from pathlib import Path
from math import ceil
import subprocess
import sys

from engine import D, F, H, END, FIRST, HERE, decisions, frames, np, pd, tape

sys.path.insert(0, str(HERE.parent/"v21-execution"))
from rules21 import risk, simulate

LEGACY = HERE.parents[1]/"codex-b/versions"
REFERENCE = "reference"
HISTORY = "history"


def rates(anchor, origin, raw):
    if anchor:
        fees = pd.read_csv(LEGACY.parent/"data/bn-funding.csv")
        last = pd.read_csv(LEGACY/"last-funding.csv").query('venue=="bn"')
        fees = pd.concat([fees,last],ignore_index=True)
        fees["t"] = ((fees.ts_ms+H)//(8*H))*8*H
    else:
        fees = pd.read_csv(HERE/"inputs/funding.csv")
    ix = (fees.t.to_numpy()-origin)//F
    use = (ix>0)&(ix<=len(raw))
    ix = ix[use]
    assert (np.diff(ix)==96).all()
    assert ix[0] <= ((END if anchor else FIRST)-origin)//F+96
    assert len(raw)-ix[-1]<=96
    rate = fees.rate.to_numpy()[use]
    mark = fees.mark.to_numpy()[use]
    missing = np.isnan(mark)
    ledger = np.zeros(len(raw)+1)
    ledger[ix] = rate*np.where(missing, raw[ix-1,3],mark)
    proxies = np.zeros(len(ledger),int)
    proxies[ix] = missing
    assert np.isfinite(ledger).all()
    return ledger.cumsum(),proxies.cumsum()


def value(s, entry, exit_price, fee=5, slip=2):
    buy = entry*(1+s*slip/10000)
    sell = exit_price*(1-s*slip/10000)
    return (10000*s*(sell-buy)-fee*(buy+sell))/entry


def fill(raw,ix):
    while ix<len(raw) and raw[ix,4]==0:
        ix += 1
    if ix>=len(raw):
        raise ValueError("No executable open by cutoff")
    return ix


def one_hour(raw, origin, trade, start, method):
    i = (trade["t"]-origin)//F-1
    assert i+12<len(raw) and start<=i+12
    unit = 100 if trade["t"]<1651363200000 else 10
    window = raw[i-14:i+13,:4]
    scaled = np.rint(window*unit)
    np.testing.assert_allclose(scaled,window*unit,rtol=0,atol=1e-6)
    bars = scaled.astype(int).tolist()
    width = risk(bars,14)
    out,_ = simulate(bars,{},14,start-i+14,trade["s"],width,method)
    j = out["exit_i"]+i-14
    # There is no quote for a simulated trade if the exchange reported zero volume.
    assert raw[j,4]>0
    when = j+int(out["reason"]=="expiry")
    return when,out["exit_price"]/unit,out["reason"],out["width"],out["initial"]


def execute(trades,method,origin,raw,funding,delay=1):
    records = []
    funds,proxies = funding
    for trade in trades:
        t,s = trade["t"],trade["s"]
        want = (t-origin)//F+delay
        a = fill(raw,want)
        x = raw[a,0]
        width,extra = 0,0
        if method in ("Trend","NoFlow","Delay"):
            goal = (trade["end"]-origin)//F+delay
            if goal>=len(raw):
                b,y,reason = len(raw),raw[-1,3],"pending"
            else:
                b = fill(raw,goal)
                y,reason = raw[b,0],trade["out"]
                extra = b-goal
        else:
            b,y,reason,width,_ = one_hour(raw,origin,trade,a,method)
        assert b>=a and y>0
        payment = -10000*s*(funds[b]-funds[a])/x
        gross = s*10000*(y/x-1)
        net = value(s,x,y)
        records.append(dict(method=method,t=t,s=s,trigger=trade["trigger"],reason=reason,
            entry_ms=origin+a*F,exit_ms=origin+b*F,width_min=width,entry=x,exit_price=y,
            extra_bars=a-want+extra,gross=gross,net=net,funding=payment,proxy_slots=proxies[b]-proxies[a],
            funded=net+payment,stress=value(s,x,y,10,5)+payment))
    d = pd.DataFrame(records)
    d["year"] = pd.to_datetime(d.t,unit="ms",utc=True).dt.year
    assert (d.entry_ms.to_numpy()[1:]>=d.exit_ms.to_numpy()[:-1]).all()
    return d


def match(d):
    ref = pd.read_csv(LEGACY/"results/trend.csv")
    assert len(d)==len(ref)==27
    for key,col in zip(["t","s","end","entry","exit_price","gross","net","funded"],
                       ["t","s","end","entry","exitSim","gross","common_net","funded"]):
        v = d.exit_ms-F if key=="end" else d[key]
        np.testing.assert_allclose(v,ref[col],rtol=0,atol=1e-7)
    print("Matched 27 source trades including costs and funding",flush=True)


def drawdown(d,origin,raw,funds):
    # Constant unit notional. Count accrued funding and hypothetical fees at each close.
    total = 0.
    curve = [np.array([0.])]
    for r in d.itertuples():
        a,b = (r.entry_ms-origin)//F,(r.exit_ms-origin)//F
        k = np.arange(a,b)
        k = k[raw[k,4]>0]
        mark = value(r.s,r.entry,raw[k,3])-10000*r.s*(funds[k+1]-funds[a])/r.entry
        curve.append(total+mark)
        total += r.funded
        curve.append(np.array([total]))
    def dd(v):
        return (np.maximum.accumulate(v)-v).max()
    return dd(np.r_[0.,d.funded.cumsum()]),dd(np.concatenate(curve))


def summarize(d,origin,raw,funds):
    scopes = {"all":d,"long":d[d.s==1],"short":d[d.s==-1],
              "closed":d[d.reason!="pending"]}
    if origin!=END:
        scopes.update({str(year):a for year,a in d.groupby("year")})
    rows = []
    for label,g in scopes.items():
        if g.empty:
            continue
        closed,mtm = drawdown(g,origin,raw,funds)
        x = g.funded
        rows.append(dict(method=g.method.iloc[0],period=label,n=len(g),wins=(x>0).sum(),
            hours=((g.exit_ms-g.entry_ms+g.width_min*30000)/H).mean(),
            gross=g.gross.mean(),net=g.net.mean(),funding=g.funding.mean(),funded=x.mean(),
            median=x.median(),sum_bp=x.sum(),stress=g.stress.mean(),ex_top3=x.sort_values().iloc[:-3].mean(),
            closed_dd=closed,mtm_dd=mtm,proxy_slots=g.proxy_slots.sum(),extra_bars=g.extra_bars.sum()))
    return rows


def paired(book):
    trend = book.query('method=="Trend"').set_index("t").funded
    hold = book.query('method=="Hold"').set_index("t").funded
    assert trend.index.equals(hold.index)
    size = (END-FIRST)//D
    idx = (trend.index-FIRST)//D
    counts = np.bincount(idx,minlength=size)
    rng = np.random.default_rng(2102)
    starts = rng.integers(0,size,(10000,ceil(size/30)))
    def sample(series):
        # Sum full blocks using prefix sums. Truncate only the last block.
        acc = np.cumsum(np.r_[0.,series,series[:30]])
        lengths = np.minimum(30,size-np.arange(0,size,30))
        return (acc[starts+lengths]-acc[starts]).sum(axis=1)
    den = sample(counts)
    assert (den>0).all()
    for label,x in [("trend",trend),("trend_minus_hold",trend-hold)]:
        samples = sample(np.bincount(idx,weights=x,minlength=size))/den
        lo,hi = np.quantile(samples,[.0125,.9875])
        yield dict(test=label,n=len(x),estimate=x.mean(),lo=lo,hi=hi,valid=len(samples))


def run(out,only_anchor):
    if out.exists() or not __debug__:
        raise ValueError("Use a fresh directory and keep assertions on")
    subprocess.run(["sha256sum","--quiet","-c","INPUTS.sha256"],cwd=HERE,check=True)
    rows,changes,books,summary = [],[],[],[]
    for anchor in (True,False):
        segment = REFERENCE if anchor else HISTORY
        origin,start,raw,spot = tape(anchor)
        funding = rates(anchor,origin,raw)
        stream = list(frames(raw,spot,origin,start))
        for flow in (True,False):
            model = "Trend" if flow else "NoFlow"
            trades,moves = decisions(stream,flow)
            rows.append(pd.DataFrame(trades).assign(sample=segment,model=model))
            changes.append(pd.DataFrame(moves).assign(sample=segment,model=model))
            methods = ["Trend","Delay","Hold","Stop","Runner"] if flow else ["NoFlow"]
            for method in methods:
                d = execute(trades,method,origin,raw,funding,2 if method=="Delay" else 1)
                if anchor and method=="Trend":
                    match(d)
                    if only_anchor:
                        return
                books.append(d.assign(sample=segment))
                for stats in summarize(d,origin,raw,funding[0]):
                    summary.append(dict(sample=segment,**stats))
    book = pd.concat(books,ignore_index=True)
    score = pd.DataFrame(summary)
    tests = pd.DataFrame(paired(book.query('sample=="history"')))
    main = score.query('sample=="history" and method=="Trend"')
    overall = main[main.period=="all"].iloc[0]
    delay = score.query('sample=="history" and method=="Delay" and period=="all"').iloc[0]
    years = main[main.period.str.isnumeric()]
    assert len(years)==4
    tests["candidate"] = ((tests.lo>0).all() and overall.n>=80 and (years.funded>0).sum()>=3
                           and min(overall.ex_top3,overall.stress,delay.funded)>0)
    out.mkdir(parents=True)
    for name,df in dict(summary=score,trades=book,signals=pd.concat(rows),
                        stops=pd.concat(changes),tests=tests).items():
        df.to_csv(out/(name+".csv"),index=False,float_format="%.14g")
    print(tests.to_string(index=False))


if __name__=="__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--output",type=Path,required=True)
    parser.add_argument("--anchor-only",action="store_true")
    args = parser.parse_args()
    run(args.output,args.anchor_only)
