"""Fixed B13 clocks and a separate exploratory clock. No evaluation labels."""
from pathlib import Path
import sys
HERE = Path(__file__).resolve().parent
BOX = HERE.parent
sys.path.insert(0,str(BOX))
import lock as old
from lock import pd, np, json, STEP, TRAIN, CAL, M, COLS, SCREEN, HistGradientBoostingClassifier
from flow_source import buys


def candles(v):
    b = old.bars(v)
    extra = pd.read_csv(HERE/f'extend/inputs/{v}-5m.csv.gz',float_precision='round_trip')
    buyer = np.r_[buys(v,b),extra.buy]
    full = pd.concat([b, extra[COLS]],ignore_index=True)
    old.validate(full)
    assert len(full)==len(buyer)
    assert ((np.isnan(buyer))|((buyer>=0)&(buyer<=full.volume+1e-7))).all()
    return full,buyer


def pressure(b, buyer):
    # Every input here, including the associated price response, ends by T-5.
    net = pd.Series(2*buyer-b.volume)
    c = b.close
    signed,shared = {},{}
    for n in (1,3,6,12,24):
        h,l = b.high.rolling(n).max(),b.low.rolling(n).min()
        q = net.rolling(n).sum()/b.volume.rolling(n).sum()
        move = (c-b.open.shift(n-1))/(h-l).clip(lower=.01)
        signed['delta'+str(n)] = q
        signed['divergence'+str(n)] = q-move
        signed['edge'+str(n)] = q*((2*c-h-l)/(h-l).clip(lower=.01)).abs()
        shared['agreement'+str(n)] = q*move
    signed['change'] = signed['delta3']-signed['delta24']
    x,z = pd.DataFrame(shared).shift(),pd.DataFrame(signed).shift()
    return np.stack([np.column_stack([x,s*z]) for s in (1,-1)]), z


def labels(b,meta,idx):
    assert max(idx)+37<len(b)
    strict,valid,risk = [],[],[]
    p = b.close.to_numpy()[idx+1,None]
    entered = ((b.high.to_numpy()[idx+1]<=meta.hi.to_numpy()[idx]) &
               (b.low.to_numpy()[idx+1]>=meta.lo.to_numpy()[idx]))
    fwd = idx[:,None]+np.arange(2,38)
    h,l = b.high.to_numpy()[fwd],b.low.to_numpy()[fwd]
    for s in (1,-1):
        win = old.target(b,meta,idx,s)
        assert not win[~entered].any()
        best,worst = (h,l) if s==1 else (l,h)
        stop = old.first(s*(worst-p)<=-.005*p+1e-8)
        take = old.first(s*(best-p)>=.01*p-1e-8)
        loss = (stop<=take)&(stop<999)
        assert not (win&loss).any()
        strict.extend(win)
        valid.extend(entered)
        risk.extend(loss)
    return np.asarray(strict),np.asarray(valid),np.asarray(risk)


def predict(x, train, out, y):
    model = HistGradientBoostingClassifier(max_iter=60,max_leaf_nodes=7,learning_rate=.05,
        min_samples_leaf=80,l2_regularization=2,early_stopping=False,random_state=13)
    fit = np.vstack(x[:,train])
    assert np.isfinite(fit).all() and np.isfinite(x[:,out]).all()
    model.fit(fit,y)
    z = np.full((2,x.shape[1]),np.nan)
    for i in range(2):
        z[i,out] = model.predict_proba(x[i,out])[:,1]
    return z


def votes(x, train, out, y):
    win,valid,risk = y
    success = predict(x,train,out,win)
    enter = train[valid[:len(train)]]
    stopped = predict(x,enter,out,risk[valid])
    return success-.5*stopped


def build(v):
    b,buy = candles(v)
    m,price = old.features(b)
    flow,delta = pressure(b,buy)
    t = b.t.to_numpy()
    ok = (t%(15*M)==0) & m.box.eq(1).to_numpy() & (np.arange(len(b))>288)
    valid = np.isfinite(flow).all(axis=(0,2))
    tr0 = np.flatnonzero(ok & (t+245*M<=t[TRAIN]))
    tr = tr0[valid[tr0]]
    ca = np.flatnonzero(ok & (t>=t[TRAIN]) & (t+245*M<=t[CAL]))
    out = np.flatnonzero((t>=t[TRAIN]) & (t%(15*M)==0))
    assert t[tr[-1]]+245*M<=t[ca[0]] and t[ca[-1]]+245*M<=t[CAL]
    train_b,train_m = b.iloc[:TRAIN],m.iloc[:TRAIN]
    base = predict(price,tr0,out,labels(train_b,train_m,tr0)[0])
    y = labels(train_b,train_m,tr)
    a = votes(price,tr,out,y)
    z = votes(np.concatenate([price,flow],axis=2),tr,out[valid[out]],y)
    z[:,~valid] = a[:,~valid]
    starts = ok & (t>=t[CAL])
    def choose(scores):
        top = scores.max(0)
        cut = np.quantile(top[ca],.8)
        vote = np.sign(scores[0]-scores[1])
        use = old.cooldown(t,starts & (top>=cut)&(vote!=0))
        return np.where(use,vote,0).astype(int),cut
    m['B13'],base_cut = choose(base)
    m['Scout'],cut = choose(z)
    for method,score in [('Price',a),('Flow',z)]:
        side = np.sign(score[0]-score[1])
        m[method] = np.where(m.B13==0,0,np.where(side==0,m.B13,side)).astype(int)
        m[method+'_long'],m[method+'_short'] = score
    m['Follow'] = np.where(m.B13!=0,m.trend,0)
    m['active'] = valid.astype(int)
    m['pressure15'],m['pressure120'] = delta.delta3,delta.delta24
    m['period']='context'
    m['venue']=v
    for name,(start,end) in {**old.PANEL,'new':(1798820400000,1798848000000)}.items():
        m.loc[(t>=start)&(t+185*M<=end),'period']=name
    g = m[(t>=t[CAL]) & (t%(15*M)==0)]
    ref = pd.read_csv(BOX/'locked.csv.gz')
    ref = ref[ref.venue==v]
    for key in ('t','box','B13','Follow','period'):
        np.testing.assert_array_equal(ref[key],g[key].iloc[:len(ref)])
    info = dict(train=len(tr),quarantined=len(tr0)-len(tr),cal=len(ca),last_train=int(t[tr[-1]]),
                last_cal=int(t[ca[-1]]),scout_cut=cut,b13_cut=base_cut,original_checked=len(ref))
    print(v,info,g[g.B13!=0].groupby('period').active.agg(['size','sum']))
    return g,info


def main(dest):
    dest.mkdir(parents=True,exist_ok=True)
    rows,training = [],{}
    for v in ('bn','okx'):
        g,training[v] = build(v)
        rows.append(g)
    pd.concat(rows).to_csv(dest/'locked.csv.gz',index=False,compression={'method':'gzip','mtime':0})
    (dest/'training.json').write_text(json.dumps(training,indent=2)+'\n')


if __name__=='__main__':
    main(Path(sys.argv[1]) if len(sys.argv)>1 else HERE)
