"""Score the locked directions, never replacing a flat, late or unpriced observation."""
from functools import lru_cache
import numpy as np
import pandas as pd
from .source import check, digest, ROOT, PARENT, TERMS, M, SPANS
from .features import SIMPLE
from .quotes import LAGS, PRIMARY
from .tape import roster

ARMS = ["K","V","C","H","U",*SIMPLE]
KEY = ["window","method","lag"]
PRIOR_HASH = "04dc2cc07de279ed47fa9abaf296440d9c61357c0f0dec09fc4922aeb6cab661"
WAVE_HASH = "1f07fcab75be048e239158d54891fa56e0f2a2e63af33b1d4c5ecd0d17c5178d"


def calendar(name):
    lo,hi = SPANS[name]
    return pd.date_range(pd.Timestamp(lo,unit="ms"),pd.Timestamp(hi,unit="ms"),freq="MS",
                         inclusive="left").strftime("%Y-%m")


def calls():
    sel,blocked = roster()
    states = pd.read_csv(ROOT/"locked/states.csv.gz")
    k = states[(states.clock=="K") & (states.reason=="send")].copy()
    pieces = [sel.rename(columns={"clock":"method"})]
    for other in ["U",*SIMPLE]:
        pieces.append(k[["window","t"]].assign(method=other,direction=k[other]))
    book = pd.concat(pieces,ignore_index=True)
    book["used"] = 1
    all_rows = pd.concat([book,blocked.rename(columns={"clock":"method"}).assign(used=0)],
                         ignore_index=True)
    all_rows["volume_at_t"] = all_rows.t.isin(states.loc[states.clock=="V","t"]).astype(int)
    check(not all_rows.duplicated(["method","t"]).any(), "repeated forecast")
    return all_rows


@lru_cache(maxsize=1)
def charges():
    f = pd.read_csv(ROOT/"settlements.csv",float_precision="round_trip")
    check(f.boundary.diff().dropna().eq(TERMS).all() and f.event_ms.is_monotonic_increasing,
          "funding series")
    check(f.boundary.iloc[0]==SPANS["primary"][0] and
          f.boundary.iloc[-1]+TERMS==SPANS["recent"][1], "funding coverage")
    return f.event_ms.to_numpy(),f.boundary.to_numpy(),(f.rate*f.mark).to_numpy()


def crossing(begin,end,valid,events,amount):
    # UTC event in (actual first print, actual last reference print].
    a = np.searchsorted(events,begin,side="right")
    b = np.searchsorted(events,end,side="right")
    check(np.all(~valid | (((b-a)==0)|((b-a)==1))), "multiple or reversed terms")
    use = valid & (b>a)
    cash = np.zeros(len(a))
    cash[use] = amount[a[use]]
    return use,cash


def cash(px,py,begin,end,d,events=None):
    reported,boundary,amount = charges() if events is None else events
    valid = (px>0)&(py>0)&(d!=0)
    check(np.all(~valid|((begin>0)&(end>begin)&(end-begin<TERMS))),"price interval")
    charged,fee = crossing(begin,end,valid,reported,amount)
    hourly,fee_alt = crossing(begin,end,valid,boundary,amount)
    tied = valid & (np.isin(begin,reported)|np.isin(end,reported))
    x = np.where(valid,px,np.nan)
    gross = d*(py-px)*1e4/x
    funding = d*fee*1e6/x  # USDT per BTC at mark, entry is in cents
    turnover = 1+py/x
    net = gross-funding-7*turnover
    stress = gross-funding-15*turnover
    return dict(priced=valid,funded=charged,event_tied=tied,time_changed=hourly!=charged,
                gross_bp=gross,funding_bp=funding,net_bp=net,stress_bp=stress,
                boundary_net_bp=gross-d*fee_alt*1e6/x-7*turnover,
                positive=net>0,stress_positive=stress>0)


def evaluate(g,mode):
    d = g.direction.to_numpy()
    buy = d==1
    def get(key):
        if mode=="wait" and key=="entry":
            return g.wait_entry.to_numpy(), g.wait_entry_ms.to_numpy()
        if mode!="aggressive":
            return g[key].to_numpy(),g[key+"_ms"].to_numpy()
        take_buy = buy if key=="entry" else ~buy
        return tuple(np.where(take_buy,g[key+"_buy"+s],g[key+"_sell"+s]) for s in ("","_ms"))
    a,m = get("entry")
    b,n = get("end")
    missing = (a==0)|(b==0)
    side = np.where(missing,0,np.sign(b-a))
    right = d*side==1
    fields = dict(entry=a,end=b,entry_ms=m,end_ms=n,right=right,return_side=side,
                  flat=~missing&(a==b),missing=missing,abstain=d==0)
    fields.update(cash(a,b,m,n,d))
    if mode=="first":
        pre,hit,first = (g[k].to_numpy() for k in ("pre_sec","hit_sec","first_side"))
        early = (pre<0)&(hit>=300)&(hit<1800)&(first*d==1)&right
        fields.update(pre_sec=pre,hit_sec=hit,first_side=first,pre_move=pre>=0,
                      early=early,tie=(hit>=0)&(first==0),no_touch=hit<0,
                      fast=(hit>=0)&(hit<300),first_correct=d*first==1,
                      first_opposite=d*first==-1)
    base = g[["window","method","t","lag","direction","used","flag","wait_s","volume_at_t"]].copy()
    base["mode"] = mode
    return pd.concat([base.reset_index(drop=True),pd.DataFrame(fields)],axis=1)


def tables(market):
    q = pd.read_csv(market/"quotes.csv.gz")
    info = pd.read_csv(market/"quality.csv.gz")
    f = calls()
    check(q.groupby("t").lag.nunique().eq(len(LAGS)).all() and
          not q.duplicated(["t","lag"]).any() and set(q.lag)==set(LAGS),"receipt completeness")
    check(set(f.t)==set(q.t)==set(info.t),"unmatched time")
    joined = f.merge(info[["t","flag"]],on="t",validate="m:1").merge(q,on="t")
    check(len(joined)==len(f)*len(LAGS), "forecast quote pairs")
    first = evaluate(joined,"first")
    sent = joined[joined.used==1]
    aggr = evaluate(sent,"aggressive")
    wait = evaluate(sent[(sent.method=="K") & sent.lag.isin(PRIMARY)],"wait")
    for df in [first,aggr,wait]:
        df["month"] = pd.to_datetime(df.t,unit="ms",utc=True).dt.strftime("%Y-%m")
        df.sort_values(["used","window","method","t","lag"],ignore_index=True,inplace=True)
        check(not df.duplicated(["method","t","lag"]).any(),"duplicate score")
    return first,aggr,wait


def reproduce_h(first):
    path = PARENT/"position/results/ledger.csv.gz"
    check(digest(path)==PRIOR_HASH, "H source")
    old = pd.read_csv(path)
    old = old[(old.panel=="H")&(old.model=="O")].sort_values(["t","lag"])
    new = first[(first.method=="H") & first.lag.isin(PRIMARY)].sort_values(["t","lag"])
    check(len(new)==len(old)==1474, "previous endpoint count")
    for key in ["window","t","lag","entry","end","first_side","hit_sec","pre_sec","direction",
                "flat","missing","priced","right","early","funded"]:
        np.testing.assert_array_equal(old[key].values,new[key].values,err_msg="H "+key)
    cols = ["gross_bp","funding_bp","net_bp","stress_bp"]
    a,b = old[cols].to_numpy(),new[cols].to_numpy()
    np.testing.assert_allclose(a,b,rtol=1e-10,atol=1e-9)
    return dict(verified=len(new),max_bp_difference=float(np.nanmax(abs(a-b))),
                quality_flag_changed=int((old.flag.values!=new.flag.values).sum()))


def pair(first):
    fields = ["right","early","pre_move","return_side","net_bp","priced","missing","flat"]
    focus = first[first.lag.isin(PRIMARY)]
    ids = ["window","method","used","month","t","direction","flag","volume_at_t","wait_s"]
    def subset(lag):
        return focus[focus.lag==lag].set_index(ids)[fields].add_suffix("_"+str(lag))
    a,b = [subset(lag) for lag in PRIMARY]
    out = a.join(b,how="inner",validate="1:1").reset_index()
    check(len(a)==len(b)==len(out), "different receipt denominators")
    for key in ["right","early","pre_move","priced"]:
        out["both_"+key] = out[key+"_180"] & out[key+"_360"]
    x,y = out.return_side_180,out.return_side_360
    out["correctable"] = (x*y==1)&(out.direction*x==-1)
    out["conflict"] = x*y==-1
    out["flat_or_missing"] = (x*y==0)
    out["same_return_sign"] = x*y==1
    out["max_right_sum"] = np.maximum((x==1).astype(int)+(y==1).astype(int),
                                      (x==-1).astype(int)+(y==-1).astype(int))
    out["lost"] = out.right_180 & ~out.right_360
    out["gained"] = ~out.right_180 & out.right_360
    sure = out[out.direction!=0]
    check(sure[["both_right","correctable","conflict","flat_or_missing"]].sum(1).eq(1).all(),
          "direction partitions")
    return out
