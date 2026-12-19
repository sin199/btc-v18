"""Historical phase diagnostics. No probability fit or cumulative P&L."""
from pathlib import Path
from io import BytesIO
import subprocess, sys, runpy
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent/"v21-trend"))
from test_trend import tape, rates, value, np, pd, F

def read(mode, *args, payload=None):
    data = subprocess.check_output(["node", HERE/"replay.cjs", mode, *map(str, args)], input=payload)
    df = pd.read_csv(BytesIO(data))
    assert (np.diff(df.t) == F*3).all()
    df["start"] = (df.level.diff().ne(0) | df.side.diff().ne(0)) & df.level.ne(0)
    # No prior frame for the leftmost point of the requested sample.
    df.loc[0,"start"] = False
    df["beijing"] = pd.to_datetime(df.t, unit="ms", utc=True).dt.tz_convert("Asia/Shanghai").dt.strftime("%Y-%m-%d %H:%M")
    return df

def main():
    dest = HERE/"results"
    dest.mkdir(exist_ok=True)
    origin, start, raw, spot = tape(True)
    blob = np.r_[raw.ravel(),spot.ravel()].astype("<f8").tobytes()
    year = read("year",origin,start,payload=blob)
    week = read("week")
    assert len(year)==31841 and year.official.ne(0).sum()==5101
    ref = pd.read_csv(HERE.parent/"v16-gates/results/calls.csv").query(
        'venue=="bn" and sample=="reference" and mode=="original"')
    assert len(ref)==27
    official = np.zeros(len(year),dtype=int)
    for ev in ref.itertuples():
        official[(year.t>=ev.t)&(year.t<ev.close_ms)] = ev.s
    np.testing.assert_array_equal(year.official,official)
    assert (year.start & year.level.eq(3)).sum()==27
    week.to_csv(dest/"week.csv",index=False)
    year[year.start].to_csv(dest/"starts.csv",index=False)
    pieces=[]
    for name, d in [("year",year),("week",week)]:
        g=d.groupby(["level","side"]).agg(frames=("t","size"),starts=("start","sum")).reset_index()
        g.insert(0,"window",name)
        pieces.append(g)
    pd.concat(pieces).to_csv(dest/"counts.csv",index=False)
    okx = np.fromfile(HERE.parents[1]/"okx.bin","<f8").reshape(-1,9)
    np.testing.assert_array_equal(okx[:,0],origin+np.arange(len(raw))*F)
    okx_rates = runpy.run_path(str(HERE.parent/"v16-gates/audit.py"))["okx_rates"]
    ledger,bound = okx_rates(origin,okx)
    both = pd.concat([
        scores(year, origin, raw, *rates(True,origin,raw), 0, "bn"),
        scores(year, origin, okx[:,1:], ledger, np.zeros(len(ledger),int), bound, "okx_transfer")
    ],ignore_index=True)
    both.to_csv(dest/"directions.csv",index=False,float_format="%.8f")
    print(both.query('side==0 and delay==5').round(4).to_string(index=False))

def scores(year, origin, raw, funds, proxy, bound, venue):
    result=[]
    for ev in year[year.start].itertuples():
        for delay in [5,15]:
            a=(ev.t-origin)//F+delay//5
            for mins in [30,45,60]:
                b=a+mins//5
                row=dict(t=ev.t,level=ev.level,side=ev.side,delay=delay,minutes=mins)
                if b<len(raw) and raw[a,4]>0 and raw[b,4]>0:
                    x,y=raw[a,0],raw[b,0]
                    payment=-1e4*ev.side*(funds[b]-funds[a])/x
                    row.update(hit=int(ev.side*(y-x)>0),gross=1e4*ev.side*(y/x-1),
                               net=value(ev.side,x,y)+payment if a>=bound else np.nan,
                               proxy=int(proxy[b]-proxy[a]))
                result.append(row)
    events=pd.DataFrame(result)
    parts=[]
    for group,df in [(0,events),(1,events[events.side==1]),(-1,events[events.side==-1])]:
        a=df.groupby(["level","delay","minutes"]).agg(
            total=("t","size"),scored=("hit","count"),correct=("hit","sum"),
            accuracy=("hit","mean"),gross_bp=("gross","mean"),net_n=("net","count"),net_bp=("net","mean"),
            proxy_slots=("proxy","sum")).reset_index()
        a.insert(1,"side",group)
        parts.append(a)
    out=pd.concat(parts,ignore_index=True)
    out.insert(0,"venue",venue)
    return out

if __name__=="__main__":
    main()
