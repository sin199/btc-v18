"""Immutable opportunities. All policies share the same nominal expiry."""
from a06 import (np,pd,D,F,T,HOME,WINDOWS,MODELS,CATEGORIES,
                 prior, outcomes)


def payoff(side, entry, end, fee=5, slip=2):
    a = entry*(1+side*slip/1e4)
    z = end*(1-side*slip/1e4)
    return np.where(side!=0, (1e4*side*(z-a)-fee*(a+z))/entry,0.)


def decide(pred):
    # Predictions use relative movement aligned with the impulse. Only past prices
    # and fitted scores determine the choices, not simulated entries or exits.
    d = pred.d.to_numpy()
    ready = (pred.ready & pred.fitted).to_numpy()
    choices = {"Abstain":np.zeros_like(d), "Follow":d,"Fade":-d,
               "Reaction":np.sign(pred.reaction_bp.to_numpy()).astype(int)*d,
               "Taker":np.sign(pred.net5.fillna(0).to_numpy()).astype(int)*d}
    for m in MODELS:
        end = 1+d*pred[m+"_signed"].to_numpy()/1e4
        up,down = payoff(1,1,end),payoff(-1,1,end)
        side = np.where((up>0)&(up>down),1,np.where((down>0)&(down>up),-1,0))
        choices[m] = side
    return {k:np.where(ready,v,0) for k,v in choices.items()}


def score(k,b,frame):
    i,d = frame.i.to_numpy(),frame.d.to_numpy()
    frame["at_ms"] = b[i,0].astype(int)+F
    frame["decision_ms"] = frame.at_ms+F
    frame["reaction_bp"] = 1e4*d*(b[i+1,4]/b[i,4]-1)
    frame["go"] = np.where(frame.reaction_bp>0,"advance","stall")
    frame["pressure"] = np.select([frame.net5>0,frame.net5<0,frame.net5==0],
                                   ["agree","oppose","zero"],default="missing")
    actions = decide(frame)
    # Nothing below is available to decide().
    y,z,mins = outcomes(b,i,d)
    entry,finish = b[i+3,1],b[i+12,4]
    frame["entry"],frame["finish"] = entry,finish
    frame["label"],frame["minutes_to_hit"] = np.take(CATEGORIES,y),mins
    frame[["forward","adverse","signed"]] = z
    frame["initial_bp"] = d*(b[i,4]/b[i-3,4]-1)*1e4
    frame["pre_entry_bp"] = d*(entry/b[i,4]-1)*1e4
    delay = d[:,None]*(b[i[:,None]+[1,2],4]/b[i,None,4]-1)*1e4
    frame["wait_up"] = (delay>=50-1e-8).any(1)
    frame["wait_down"] = (delay<=-50+1e-8).any(1)
    frame["later_than_50"] = frame.pre_entry_bp>=50-1e-8
    old = pd.read_csv(HOME.parent/"a04-calibration/results/calls.csv",usecols=["i","venue","s"])
    frame["old_side"] = frame.i.map(old[old.venue==k].set_index("i").s)
    frame["a04"] = np.select([i<155*D,i>=365*D,frame.old_side.isna(),
                              frame.old_side==d],["outside","outside","none","same"],default="opposite")
    valid = (frame.ready & frame.fitted).to_numpy()
    one_hot = np.eye(3)[y]
    for m in ("Prior",*MODELS):
        probs = frame[[m+"_"+a for a in CATEGORIES]].to_numpy()
        np.testing.assert_allclose(probs[valid].sum(1),1,atol=1e-10)
        frame[m+"_error"] = np.where(valid,((probs-one_hot)**2).sum(1),np.nan)
    cash,missing = prior.funding(k,367*D)
    # W03 convention for entry on i+3 through close i+12.
    unknown = (missing[i+13]-missing[i+3])>0
    carry = np.where(unknown,np.nan,1e4*(cash[i+13]-cash[i+3])/entry)
    frame["funding_long_bp"] = carry
    frame["early_follow_bp"] = np.where(valid,payoff(d,b[i+2,1],finish),0.)
    for m,s in actions.items():
        frame[m] = s
        frame[m+"_bp"] = payoff(s,entry,finish)
    frame["late"] = b[i+4,1]
    return frame


def describe(g):
    use = g[g.ready & g.fitted]
    return dict(n=len(g),ready=len(use),missing=(~g.ready).sum(),
                start_median=g.initial_bp.median(),before_median=g.pre_entry_bp.median(),
                advanced50=g.later_than_50.sum(),wait_up=g.wait_up.sum(),wait_down=g.wait_down.sum(),
                **{c:(g.label==c).sum() for c in CATEGORIES},
                fwd_p25=g.forward.quantile(.25),fwd_p50=g.forward.median(),fwd_p75=g.forward.quantile(.75),
                adv_p50=g.adverse.median(),adv_p75=g.adverse.quantile(.75),
                terminal_mean=g.signed.mean(),follow_early=g.early_follow_bp.mean(),
                follow=g.Follow_bp.mean(),fade=g.Fade_bp.mean(),flow=g.Flow_bp.mean(),
                flow_n=(g.Flow!=0).sum())


def evaluation(table,g,venue,phase):
    tags = dict(venue=venue,phase=phase)
    table["summary"].append(dict(**tags,**describe(g)))
    for key in ("seg","d","a04","state"):
        for group,v in g.groupby(key):
            table["groups"].append(dict(**tags,by=key,group=group,**describe(v)))
    ok = g[g.ready & g.fitted]
    for m in ("Prior",*MODELS):
        probs = ok[[m+"_"+a for a in CATEGORIES]].to_numpy()
        x = dict(**tags,model=m,n=len(ok),brier=ok[m+"_error"].mean(),
                 correct=(np.take(CATEGORIES,probs.argmax(1))==ok.label).mean())
        for c in CATEGORIES:
            x["avg_"+c] = ok[m+"_"+c].mean()
        table["quality"].append(x)
    for m in ("Median",*MODELS):
        for var in ("forward","adverse"):
            y,p = ok[var],ok[m+"_"+var]
            table["space"].append(dict(**tags,model=m,side=var,n=len(y),
                estimate=p.mean(),actual=y.mean(),mae=(p-y).abs().mean()))
    for m in ("Abstain","Follow","Fade","Reaction","Taker",*MODELS):
        s = g[m].to_numpy()
        take = s!=0
        pnl = g[m+"_bp"].to_numpy()
        actual = g[take]
        known = take & g.funding_long_bp.notna().to_numpy()
        funded = pnl-s*g.funding_long_bp.to_numpy()
        table["policies"].append(dict(**tags,method=m,n=len(g),taken=take.sum(),long=(s==1).sum(),
            short=(s==-1).sum(),kept_direction=(s==g.d).sum(),
            correct=(actual[m]*(actual.finish-actual.entry)>0).sum(),net_positive=(pnl>0).sum(),
            per_call=pnl.mean(),per_taken=actual[m+"_bp"].mean(),funding_n=known.sum(),
            funded_per_taken=funded[known].mean() if known.any() else np.nan,
            late=payoff(s,g.late,g.finish).mean(),low=payoff(s,g.entry,g.finish,2,0).mean(),
            high=payoff(s,g.entry,g.finish,10,5).mean()))
    return ok


def test(k, earlier, main, g):
    day = main.i.to_numpy()//D-275
    delta = main.Price_error-main.Flow_error
    rng = np.random.default_rng(1906061)
    start = rng.integers(0,90,size=(10000,13,1))
    idx = ((start+np.arange(7))%90).reshape(10000,-1)[:,:90]
    num = np.bincount(day,weights=delta,minlength=90)[idx].sum(1)
    den = np.bincount(day,minlength=90)[idx].sum(1)
    samples = num[den>0]/den[den>0]
    lo,hi = np.quantile(samples,[.0125,.9875])
    previous = (earlier.Price_error-earlier.Flow_error).mean()
    vs_prior = (main.Prior_error-main.Flow_error).mean()
    increment = len(samples)>=9900 and lo>0 and previous>0 and vs_prior>0
    a,old = g[g.phase=="main"],g[g.phase=="earlier"]
    best = max(a.Price_bp.mean(),0.,a.Follow_bp.mean(),a.Fade_bp.mean())
    net = a.Flow_bp.mean()
    econ = net>best and (a.Flow!=0).sum()>=50 and old.Flow_bp.mean()>0
    return dict(venue=k,n=len(main),delta=delta.mean(),lo=lo,hi=hi,valid=len(samples),
                earlier=previous,vs_prior=vs_prior,increment=increment,per_call=net,
                best_control=best,earlier_per_call=old.Flow_bp.mean(),economics=econ,
                historical_gate=increment and econ)
