"""S10. Features end at T. Only fit() may see training labels."""
from pathlib import Path
import json
import sys

import numpy as np
import pandas as pd
from scipy.special import expit
from sklearn.linear_model import LogisticRegression

HERE = Path(__file__).resolve().parent
IN = HERE/'inputs'
V23 = HERE.parent
STEP = 300000
MIN = 60000
H = (30,45,60)
WINDOW = 289
sys.path.insert(0,str(V23/'supervised'))
from core import archive, END, BASE


def utc(d):
    return pd.Timestamp(d,tz='UTC').value//10**6


def bar(source):
    return pd.read_csv(IN/(source+'.csv.gz'),index_col='t',float_precision='round_trip')


def inputs(era):
    if era=='prior':
        return bar('perp'),bar('spot')
    if era!='90d':
        raise ValueError(era)
    spot = bar('latest')
    f = archive('bn',END).set_index('t')
    f['buy'] = np.fromfile(BASE/'binance.bin','<f8').reshape(END,10)[:,7]
    f = f.loc[spot.index,['close','volume','buy']]
    return f.rename(columns={'close':'price','volume':'vol'}),spot


def check(a):
    if (list(a)!=['price','vol','buy'] or len(a)<WINDOW or
        a.index.dtype.kind!='i' or a.index[0]%STEP or not (np.diff(a.index)==STEP).all()
        or not np.isfinite(a.values).all() or not (a.price>0).all()
        or not a.buy.between(0,a.vol).all()):
        raise ValueError('bad BTC tape')


def features(f,s):
    check(f)
    check(s)
    if not f.index.equals(s.index):
        raise ValueError('mismatched clocks')
    valid = (f.vol.gt(0)&s.vol.gt(0)).rolling(WINDOW).min().eq(1)
    c,a = (10000*np.log(z.price) for z in (f,s))
    r = c.diff()
    scale = r.pow(2).rolling(288).mean().pow(.5).clip(lower=1)
    prem = c-a
    basis = (prem-prem.rolling(96).mean())/prem.rolling(96).std().clip(lower=.4)
    perp = {}
    both = dict(basis=basis)
    energy = dict(log_sigma=np.log(scale),spread=basis.abs())
    for k in (1,3,6,12,48):
        vol = scale*np.sqrt(k)
        move = c.diff(k)/vol
        eff = c.diff(k)/r.abs().rolling(k).sum().clip(lower=.01)
        flow,flow_s = [2*q.buy.rolling(k).sum()/q.vol.rolling(k).sum().replace(0,np.nan)-1
                       for q in (f,s)]
        rel,rel_s = [np.log(q.vol.rolling(k).mean().clip(lower=.01)/
                            q.vol.rolling(288).mean().clip(lower=.01)) for q in (f,s)]
        for name,value in dict(change=move,eff=eff,taker=flow,impact=move*rel,
                               impulse=move*eff.abs(),absorb=flow*move.abs()).items():
            perp[f'{name}_{k}'] = value
        for name,value in dict(cash=a.diff(k)/vol,diff=prem.diff(k),spot=flow_s,
                               lead=move*(rel_s-rel),gap=flow_s-flow,
                               align=move*flow*flow_s,squeeze=basis*move.abs(),
                               divergence=move*(flow_s-flow).abs()).items():
            both[f'{name}_{k}'] = value
        for name,value in dict(amplitude=move.abs(),volume=rel,activity=rel_s,
                               noise=r.abs().rolling(k).mean()/scale,
                               pressure=(flow-flow_s).abs()).items():
            energy[f'{name}_{k}'] = value
    groups = {'P':perp,'S':{**perp,**both},'space':energy}
    return {k:pd.DataFrame(v).where(valid,axis=0) for k,v in groups.items()},scale


def boundaries(index,good,h):
    mature = index+(h+5)*MIN
    clean = good & (mature+60*MIN<=utc('2024-09-01'))
    train = clean & (mature+60*MIN<=utc('2024-07-01'))
    calib = clean & (index>utc('2024-07-01'))
    if not train.any() or not calib.any() or mature[train].max()+60*MIN>=index[calib].min():
        raise ValueError('training / calibration separation')
    return train,calib


def design(frame,cfg):
    if list(frame)!=cfg['names']:
        raise ValueError('wrong features')
    return ((frame.to_numpy()-cfg['center'])/cfg['scale']).clip(-5,5)


def fit(f,s):
    if f.index[-1]>utc('2024-09-01'):
        raise ValueError('evaluation rows in fit')
    X,vol = features(f,s)
    models = {}
    for h in H:
        future = (f.price.shift(-1-h//5)/f.price.shift(-1)-1)*10000
        target = (.5*np.sign(future)+.5*(future/(vol*np.sqrt(h/5))).clip(-1,1)).to_numpy()
        movement = (future.abs()>14).to_numpy()
        good = (X['S'].notna().all(axis=1) & f.vol.shift(-1).gt(0)
                & f.vol.shift(-1-h//5).gt(0)).to_numpy()
        tr,ca = boundaries(f.index.to_numpy(),good,h)
        model = {'train':int(tr.sum()),'calib':int(ca.sum()),'latest_label':int(f.index[ca][-1]+(h+5)*MIN)}
        for key,frame in X.items():
            z = frame.to_numpy()[tr]
            center = z.mean(axis=0) if key=='space' else np.zeros(z.shape[1])
            std = np.sqrt(((z-center)**2).mean(axis=0)).clip(min=1e-6)
            cfg = dict(names=list(frame),center=center.tolist(),scale=std.tolist())
            u = design(frame,cfg)
            if key=='space':
                clf = LogisticRegression(C=.001,max_iter=500,tol=1e-9).fit(u[tr],movement[tr])
                cfg.update(weights=clf.coef_[0].tolist(),bias=float(clf.intercept_[0]))
                quality = expit(u[ca]@clf.coef_[0]+clf.intercept_[0])
            else:
                x = u[tr]
                w = np.linalg.solve(x.T@x+np.eye(x.shape[1])*.1*len(x),x.T@target[tr])
                score = u[ca]@w
                # calibrate the chance of a correct call, never flip the learned sign
                hit = score*future.to_numpy()[ca]>0
                slope = LogisticRegression(fit_intercept=False,C=1,tol=1e-9).fit(
                    np.abs(score[:,None]),hit).coef_[0,0]
                cfg.update(weights=w.tolist(),bias=0.,slope=float(slope))
                quality = abs(score)
            cfg['cut'] = float(np.quantile(quality,.75))
            model[key] = cfg
        models[str(h)] = model
    return models


def infer(X,models,h):
    cfg = models[str(h)]
    scores = {k:design(v,cfg[k])@cfg[k]['weights']+cfg[k]['bias'] for k,v in X.items()}
    out = pd.DataFrame(index=X['S'].index)
    for k in ('P','S'):
        out[k] = np.nan_to_num(np.sign(scores[k])).astype(int)
    out['strength'] = abs(scores['S'])
    out['p_hit'] = expit(out.strength*cfg['S']['slope'])
    out['p_space'] = expit(scores['space'])
    out['J'] = out.S.where((out.strength>=cfg['S']['cut'])&(out.p_space>=cfg['space']['cut']),0)
    return out


def decide(f,s,models):
    """Last closed window. Raw research outputs only, never authorize an order."""
    X,_ = features(f,s)
    if X['S'].iloc[-1].isna().any():
        raise ValueError('no trade in feature window')
    return {h:infer(X,models,h).iloc[-1].to_dict() for h in H}


def save_csv(frame,path):
    frame.to_csv(path,index=False,float_format='%.10f',compression=dict(method='gzip',mtime=0))


def lock(out):
    out.mkdir(exist_ok=False)
    prior = inputs('prior')
    models = fit(*(b.loc[:utc('2024-09-01')] for b in prior))
    (out/'weights.json').write_text(json.dumps(models,sort_keys=True,allow_nan=False)+'\n')
    t9 = pd.read_csv(V23/'t9/locked.csv.gz',usecols=['period','venue','h','t','w','g2'])
    d8 = pd.read_csv(V23/'d8/locked.csv.gz',usecols=['period','venue','h','t','d1','d6','l1'])
    later = t9[t9.period.eq('90d')].merge(d8,validate='1:1')
    assert len(later)==25896*6
    rows = []
    for era in ('prior','90d'):
        f,s = prior if era=='prior' else inputs(era)
        X,_ = features(f,s)
        for h in H:
            table = infer(X,models,h).reset_index()
            if era=='prior':
                t = np.arange(utc('2024-09-01')+STEP,utc('2024-12-16')-65*MIN+STEP,STEP)
            else:
                t = np.sort(later.t.unique())
            q = table.set_index('t').loc[t].reset_index()
            q['era'],q['h'] = era,h
            assert models[str(h)]['latest_label']+60*MIN<t.min()
            rows.append(q)
    save_csv(pd.concat(rows),out/'calls.csv.gz')
    save_csv(later.sort_values(['venue','h','t']),out/'old.csv.gz')


if __name__=='__main__':
    lock(Path(sys.argv[1]))
