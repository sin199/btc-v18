"""Use frozen models and identical timestamps for all paired paper comparisons."""
import argparse
import os
for env_key in ("MKL_NUM_THREADS", "OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS"):
    os.environ[env_key] = "1"

import numpy as np
import pandas as pd

import baselines
import v23q as q

METHODS = ("g2", "d1", "d6", "l1", "trend", "fade", "q_l1", "q_gate", "q_all")
PAIRS = (("q_l1","g2"), ("q_gate","g2"), ("q_all","g2"), ("q_all","d1"), ("q_all","d6"),
         ("q_all","l1"), ("q_all","trend"), ("q_all","fade"))


def infer(venue, bars, i, weights):
    # Technical inputs and competing models are cut off at the last issuance time.
    tape = bars.iloc[:i[-1]+1]
    f, state = q.features(tape)
    assert list(f) == weights["features"]
    x = f.to_numpy()[i]
    d1, d6, l1, g2 = baselines.predictions(venue, tape, i)
    minutes_ago = tape.close.shift(12).to_numpy()[i]
    trend = np.sign(tape.close.to_numpy()[i]-minutes_ago).astype(int)
    for j, h in enumerate(q.HORIZONS):
        bundle = weights["bundles"][str(h)]
        sigma = f.ewvol.to_numpy()[i] * np.sqrt(h//5)
        head = bundle["heads"][bundle["selected"]]
        p, expected, interval, up, down, inner, outer = q.distribution(bundle,head,x,sigma)
        fixed, gate, all_sides = q.decisions(bundle, expected, l1[:, j])
        data = dict(venue=venue,t=tape.t.to_numpy()[i],h=h, state=state[i],
                    sigma=sigma, family=bundle["selected"], expected_bp=expected,
                    low_bp=interval[:, 0], high_bp=interval[:, 1],
                    p_up=up,p_down=down, inner_bp=inner,outer_bp=outer,
                    g2=g2[:, j],d1=d1[:, j],d6=d6[:, j],l1=l1[:, j],trend=trend,fade=-trend,
                    q_l1=fixed,q_gate=gate,q_all=all_sides)
        for k, label in enumerate(q.CLASSES):
            data["p_"+label] = p[:, k]
        for name, other in bundle["heads"].items():
            data.update({f"{name}_{label}":v for label,v in zip(q.CLASSES,
                         q.distribution(bundle,other,x,sigma)[0].T)})
        yield h, pd.DataFrame(data)


def calls(venue, tape, start, weights):
    q.validate(tape)
    i = np.flatnonzero((tape.t >= start).to_numpy())[:-12]
    close = tape.close.to_numpy()
    for h, data in infer(venue,tape,i,weights):
        n = h // 5
        origin, final = close[i],close[i+n]
        hi = np.lib.stride_tricks.sliding_window_view(tape.high.to_numpy(), n).max(axis=1)[i+1]
        lo = np.lib.stride_tricks.sliding_window_view(tape.low.to_numpy(), n).min(axis=1)[i+1]
        data["target_t"] = tape.t.to_numpy()[i+n]
        data["start_px"],data["end_px"] = origin,final
        data["predict_low_px"] = origin*np.exp(data.low_bp/1e4)
        data["predict_high_px"] = origin*np.exp(data.high_bp/1e4)
        data["ret_bp"] = (final/origin-1)*1e4
        data["log_bp"] = np.log(final/origin)*1e4
        data["up_path_bp"] = (hi/origin-1)*1e4
        data["down_path_bp"] = (lo/origin-1)*1e4
        data["actual"] = np.sign(final-origin).astype(int)
        data["actual_class"] = q.labels(data.log_bp, data.inner_bp, data.outer_bp)
        data["nonoverlap"] = np.arange(len(data)) % n == 0
        for name in METHODS:
            side = data[name]
            data[name+"_net_bp"] = side*data.ret_bp - (side != 0)*q.COST
        yield data


def mean(x):
    return float(np.mean(x)) if len(x) else np.nan


def summary(group, name):
    side, actual = group[name].to_numpy(), group.actual.to_numpy()
    on = side != 0
    correct = side*actual > 0
    net = group[name+"_net_bp"].to_numpy()
    nonoverlap = group.nonoverlap.to_numpy()
    curve = np.r_[0, net[nonoverlap].cumsum()]
    up, down = group.up_path_bp.to_numpy(), group.down_path_bp.to_numpy()
    mfe = np.maximum(0,np.where(side > 0, up, -down))
    mae = np.maximum(0,np.where(side > 0, -down,up))
    return dict(method=name, n=len(group), calls=int(on.sum()), hits=int(correct.sum()),
                coverage=mean(on), accuracy=mean(correct[on]),
                true_up=int((actual > 0).sum()), true_down=int((actual < 0).sum()),
                up_recall=mean(correct[actual > 0]), down_recall=mean(correct[actual < 0]),
                net_per_trade=mean(net[on]), net_per_slot=mean(net),
                stress_per_trade=mean(net[on]-(q.STRESS-q.COST)),
                mfe=mean(mfe[on]), mae=mean(mae[on]),
                nonoverlap_trades=int((nonoverlap & on).sum()),
                max_drawdown_nonoverlap_bp=float((np.maximum.accumulate(curve)-curve).max()))


def paired(group, candidate, base):
    a,b,y = (group[col].to_numpy() for col in (candidate,base,"actual"))
    both = (a != 0) & (b != 0)
    added, dropped = (a != 0) & (b == 0), (a == 0) & (b != 0)
    ca,cb = a*y > 0, b*y > 0
    net = group[candidate+"_net_bp"] - group[base+"_net_bp"]
    blocks = pd.DataFrame(dict(day=group.t//q.DAY,net=net,hit=ca.astype(int)-cb)).groupby("day")
    days = blocks.agg({"net":"sum","hit":"sum"}).to_numpy()
    sizes = blocks.size().to_numpy()
    interval = [np.nan]*4
    if len(sizes) >= 10:
        pick = np.random.default_rng(406).integers(0,len(sizes),size=(4000,len(sizes)))
        sims = days[pick].sum(axis=1)/sizes[pick].sum(axis=1)[:,None]
        interval = np.quantile(sims,[.025,.975],axis=0).T.ravel()
    return dict(candidate=candidate,base=base,n=len(group), common=int(both.sum()),
                candidate_hits=int(ca.sum()), base_hits=int(cb.sum()),
                more_correct=int(ca.sum()-cb.sum()), fewer_calls=int((b!=0).sum()-(a!=0).sum()),
                changed_right=int((both & ca & ~cb).sum()), changed_wrong=int((both & ~ca & cb).sum()),
                blocked_wrong=int((dropped & ~cb).sum()), dropped_right=int((dropped & cb).sum()),
                added_right=int((added & ca).sum()), added_wrong=int((added & ~ca).sum()),
                candidate_hits_common=int((both & ca).sum()), base_hits_common=int((both & cb).sum()),
                delta_net_per_slot=mean(net), utc_day_blocks=len(sizes),
                net_lo=interval[0],net_hi=interval[1],hit_lo=interval[2],hit_hi=interval[3])


def calibration(group):
    y = group.actual_class.to_numpy()
    for family in ("logit", "boost", "mlp"):
        p = group[[family+"_"+k for k in q.CLASSES]].to_numpy()
        loss = mean(-np.log(np.clip(p[np.arange(len(y)),y],1e-15,1)))
        brier = mean(np.square(p - np.eye(5)[y]).sum(axis=1))
        yield dict(family=family, n=len(y), log_loss=loss, brier=brier)


def reliability(group):
    for direction, column in ((1,"p_up"),(-1,"p_down")):
        p = group[column].to_numpy()
        for lo, hi in ((0,.4),(.4,.5),(.5,.6),(.6,.7),(.7,1.000001)):
            rows = (p >= lo) & (p < hi)
            yield dict(side=direction, lower=lo, upper=min(hi,1), n=int(rows.sum()),
                       mean_p=mean(p[rows]), realized=mean(group.actual.to_numpy()[rows]==direction))


def evaluate(out, frozen, fresh):
    out.mkdir(parents=True, exist_ok=False)
    lock = q.json.loads((fresh/"lock.json").read_text())
    results=[]
    for venue in q.VENUES:
        weights=q.load(venue,frozen)
        old=baselines.old
        archive=baselines.core.archive(venue,baselines.core.END)
        extension=old.extension(venue)
        path=fresh/(venue+".csv")
        if lock[path.name] != q.digest(path):
            raise ValueError("new test tape changed")
        new=pd.read_csv(path, float_precision="round_trip")
        np.testing.assert_array_equal(new.t,np.arange(q.NEW_START-288*q.STEP,q.NEW_END+q.STEP,q.STEP))
        for period, tape, start in (
                ("archive_development",archive,archive.t.iloc[baselines.core.CAL]),
                ("dec18_28_development",extension,extension.t.iloc[288]),
                ("new_history",new,q.NEW_START)):
            results.extend(frame.assign(period=period) for frame in calls(venue,tape,start,weights))
    tape=pd.concat(results,ignore_index=True)
    tape.to_csv(out/"calls.csv.gz",index=False,float_format="%.9g",compression={"method":"gzip","mtime":0})
    tape[tape.period=="new_history"].to_csv(out/"new_calls.csv",index=False,float_format="%.9g")
    stats,pairs,cal,rel,regime,blocks=[],[],[],[],[],[]
    for (period,venue,h),group in tape.groupby(["period","venue","h"],sort=True):
        base=dict(period=period,venue=venue,h=h)
        for label,sample in (("all",group),("nonoverlap",group[group.nonoverlap])):
            keys=dict(**base,sample=label)
            stats.extend(dict(**keys,**summary(sample,n)) for n in METHODS)
            pairs.extend(dict(**keys,**paired(sample,a,b)) for a,b in PAIRS)
            cal.extend(dict(**keys,**r,
                            range_coverage=mean(sample.log_bp.between(sample.low_bp,sample.high_bp)),
                            range_width_bp=mean(sample.high_bp-sample.low_bp)) for r in calibration(sample))
            rel.extend(dict(**keys,**r) for r in reliability(sample))
        for state,part in group.groupby("state"):
            regime.extend(dict(**base,state=state,**summary(part,n)) for n in ("g2","q_l1","q_gate","q_all"))
        for day,part in group.groupby(group.t//q.DAY):
            blocks.extend(dict(**base,day=pd.Timestamp(day*q.DAY,unit="ms",tz="UTC").strftime("%Y-%m-%d"),
                               **paired(part,a,b)) for a,b in PAIRS[:2])
    for name,rows in (("summary",stats),("paired",pairs),("calibration",cal),("reliability",rel),
                      ("regimes",regime),("daily",blocks)):
        pd.DataFrame(rows).to_csv(out/(name+".csv"),index=False,float_format="%.9g")
    q.save(out/"lock.json",{p.name:q.digest(p) for p in out.iterdir()})


if __name__ == "__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--frozen",type=q.Path,default=q.HERE/"frozen")
    p.add_argument("--fresh",type=q.Path,default=q.HERE/"inputs")
    p.add_argument("--out",type=q.Path,required=True)
    a=p.parse_args()
    evaluate(a.out,a.frozen,a.fresh)
