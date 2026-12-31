"""F8 same-call level, index and pressure forecast. Independent of scoring."""
from pathlib import Path
import argparse
import sys
HERE = Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent))
import predict as base
from predict import np,pd,STEP,D,H,TRAIN,CAL,END,validate,save
sys.path.insert(0,str(HERE.parents[1]/'d4'))
from fit_d4 import archive as verified_okx
from core import BASE, COLS, START

HORIZONS = (30,45,60)


def history(venue):
    b = base.archive(venue,END)
    name,width = {'okx':('okx',9),'bn':('binance',10)}[venue]
    tape = np.fromfile(BASE/(name+'.bin'),'<f8').reshape(END,width)
    b['index'],b['mark'],b['quote'] = tape[:,-2],tape[:,-1],tape[:,6]
    if venue=='okx':
        bars,buy,*_ = verified_okx()
        np.testing.assert_array_equal(b[COLS],bars[COLS])
        assert buy.isna().sum()==2
        b['buy'] = buy
    else:
        with np.load(BASE/'minute.npz') as z:
            for k,i in [('v',5),('buy',7)]:
                np.testing.assert_allclose(z[k].sum(axis=1),tape[:,i],rtol=0,atol=1e-7)
            np.testing.assert_array_equal(z['c'][:,-1],b.close)
        b['buy'] = tape[:,7]
    return b


def recent(venue):
    b = pd.read_csv(HERE/'inputs'/(venue+'.csv.gz'),float_precision='round_trip')
    np.testing.assert_array_equal(b.t,START+(END+np.arange(1,4471))*STEP)
    validate(b)
    return b


def design(b):
    validate(b)
    v,buy = b.volume,b.buy
    if ((buy.notna() & ((buy<0)|(buy>v+1e-7))).any() or
        not np.isfinite(b[['index','mark','quote']]).all().all() or
        (b[['index','mark']]<=0).any().any() or
        not (b['quote']/v).between(b.low-.01,b.high+.01).all()):
        raise ValueError('input mismatch')
    log = lambda x: 10000*np.log(x)
    c,i,m = log(b.close),log(b['index']).shift(1),log(b.mark).shift(1)
    p = c.shift(1)
    rv = c.diff().abs().rolling(144).mean().clip(lower=1.)
    basis,mark = p-i,p-m
    prem = (basis-basis.rolling(96).mean())/basis.rolling(96).std().clip(lower=.5)
    inputs = dict(premium=prem,mark=mark,mark_spread=m-i-(m-i).rolling(96).mean(),
                  body=(b.close-b.open)/(b.high-b.low).clip(lower=.1))
    pressure = {}
    for n in (1,3,6,12,24,48):
        normal = rv*np.sqrt(n)
        z = c.diff(n)/normal
        spot = i.diff(n)/normal
        path = c.diff().abs().rolling(n).sum().clip(lower=.01)
        eff = c.diff(n)/path
        high = b.high.rolling(n).max()
        low = b.low.rolling(n).min()
        loc = (2*b.close-high-low)/(high-low).clip(lower=.1)
        rel = np.log(v.rolling(n).mean()/v.rolling(144).mean()).clip(-3,3)
        wap = log(b['quote'].rolling(n).sum()/v.rolling(n).sum())
        for k,x in dict(z=z,eff=eff,loc=loc,move_vol=eff*rel,edge=(c-wap)/normal,
                        index=spot,basis=basis.diff(n),premium=prem.rolling(n).mean(),
                        trend_stress=spot*prem.abs(),basis_speed=prem*spot.abs()).items():
            inputs[f'{k}_{n}'] = x
        # The last accessible bucket closes at T-5. No rolling fill of missing volume.
        flow = ((2*buy-v).rolling(n).sum()/v.rolling(n).sum()).shift(1)
        match = flow*spot>=0
        for k,x in dict(net=flow,matched=spot*match,push=flow*spot.abs(),
                        aligned=flow*match,blocked=flow/(.5+spot.abs()),
                        repricing=flow*mark.abs(),response=c.diff()/rv*flow.abs(),
                        premium_flow=prem*flow.abs()).items():
            pressure[f'{k}_{n}'] = x
    price = pd.DataFrame(inputs).round(7)
    combined = price.join(pd.DataFrame(pressure).round(7))
    assert np.isfinite(price.iloc[D:]).all().all()
    return price,combined


def evaluate(x, head):
    if head['names']!=list(x):
        raise ValueError('unexpected input schema')
    z = np.clip(x.to_numpy()/head['scale'],-4.,4.)
    return np.round(z@head['coef'],10)


def train(b):
    assert len(b)==CAL
    x0,x1 = design(b)
    result=[]
    for h in HORIZONS:
        lead = h//5
        train = np.arange(D,TRAIN-H-lead-1)
        c = b.close.to_numpy()
        target = .5*(np.sign(c[train+lead]-c[train])+np.sign(c[train+lead+1]-c[train+1]))
        cal = np.arange(TRAIN+H,CAL-H)
        end = int(b.t.iat[train[-1]+lead+1])
        assert START+TRAIN*STEP-end>=3600000 and b.t.iat[cal[0]]-end>=3600000
        heads = []
        for x in (x0,x1):
            a = x.to_numpy()[train]
            good = np.isfinite(a).all(axis=1)
            a = a[good]
            scale = np.sqrt((a*a).mean(axis=0)).clip(min=1e-7)
            z = np.clip(a/scale,-4.,4.)
            reg = z.T@z/len(z)+.2*np.eye(z.shape[1])
            coef = np.linalg.solve(reg,z.T@target[good]/len(z))
            head = dict(n=len(a),names=list(x),scale=scale.tolist(),coef=coef.tolist())
            score = evaluate(x.iloc[cal],head)
            available = score[np.isfinite(score)]
            cut = float(np.quantile(np.abs(available),.75))
            assert cut>0
            head.update(cut=cut,cal_count=len(available))
            heads.append(head)
        result.append(dict(h=h,last_label=end,first_cal=int(b.t.iat[cal[0]]),
                           last_cal=int(b.t.iat[cal[-1]]),heads=heads))
    return result


def project(b, start, weights, votes, period, venue):
    a,both = design(b)
    for j,h in enumerate(HORIZONS):
        model = weights[j]
        assert model['h']==h and model['last_cal']+3600000<=b.t.iat[start]
        zero,one = model['heads']
        px = evaluate(a.iloc[start:],zero)
        flow = evaluate(both.iloc[start:],one)
        ok = np.isfinite(flow)
        score = np.where(ok,flow,px)
        cut = np.where(ok,one['cut'],zero['cut'])
        strong = np.abs(score)>=cut
        old = votes[:,j]
        assert np.isfinite(px).all()
        vote = lambda l: np.where((old!=0)&(l!=0),np.sign(l),old).astype(int)
        f0,f1 = vote(px),vote(score)
        f8 = np.where(strong,f1,old)
        yield pd.DataFrame(dict(period=period,venue=venue,t=b.t.to_numpy()[start:],h=h,g2=old,
                                f0=f0,f1=f1,f8=f8,flow_ok=ok.astype(int),strong=strong.astype(int),
                                px=px,flow=flow,cut=cut))


def lock(out):
    out.mkdir(parents=True,exist_ok=True)
    old = pd.read_csv(HERE.parent/'locked.csv.gz',usecols=['period','venue','t','h','g2'])
    result = []
    for venue in ('bn','okx'):
        full = history(venue)
        weights = train(full.iloc[:CAL])
        save(out/(venue+'.json'),dict(venue=venue,heads=weights))
        data = old[(old.venue==venue)&(old.period=='90d')].pivot(index='t',columns='h',values='g2')
        np.testing.assert_array_equal(data.index,full.t.iloc[CAL:-H])
        result.extend(project(full.iloc[:-H],CAL+H,weights,data.to_numpy()[H:],'90d',venue))
        b = recent(venue).iloc[:-H-1]
        g2 = base.base_votes(venue,b[COLS],base.fit_base(venue,END))[0]
        result.extend(project(b,D,weights,g2,'recent',venue))
    table = pd.concat(result,ignore_index=True)
    assert not table.duplicated(['venue','t','h']).any()
    assert len(table)==6*(25896+4169)
    table.to_csv(out/'votes.csv.gz',index=False,float_format='%.12f',
                 compression={'method':'gzip','mtime':0})
    print('Predictions locked',len(table),base.digest(out/'votes.csv.gz'))


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('out',type=Path)
    lock(parser.parse_args().out)
