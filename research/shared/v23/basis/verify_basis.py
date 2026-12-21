"""Independent scalar replay of first touches, frozen predictions and paired effects."""
import argparse
import json
import math
from pathlib import Path
import runpy

from model_basis import HERE, BASE, D, END, H, STEP, TRAIN, CAL, SIDES, RULES, required, verify, read, np, pd
from engine import read_market, SLOT
from core import features, probability
from model import digest

legacy=runpy.run_path(str(HERE.parent/'foundation/verify.py'))


def check_archives():
    log=pd.read_csv(HERE/'prices/sources.csv',keep_default_na=False)
    ok=log[log.status=='ok']
    assert ok.sha256.str.fullmatch('[0-9a-f]{64}').all()
    assert ok[ok.venue=='bn'].sha256.eq(ok[ok.venue=='bn'].official).all()
    for k,group in ok.groupby('venue'):
        path=HERE/'prices'/f'{k}.csv.gz'
        b=pd.read_csv(path,float_precision='round_trip')
        covered=set()
        for r in group.itertuples():
            assert r.end-r.start==r.rows*STEP
            assert ('/spot/' in r.url and 'BTCUSDT' in r.url) if k=='bn' else 'instId=BTC-USDT&' in r.url
            covered.update(range(r.start+STEP,r.end+STEP,STEP))
        assert len(b)==END*3 and b.t.diff().dropna().eq(STEP).all()
        assert b.close.notna().equals(b.t.isin(covered))
        assert b.close.dropna().gt(0).all() and b.volume.dropna().ge(0).all()


def raw_row(b,spot,i,lag):
    # Scalar calculation, using only a prefix ending at T or the preceding spot close.
    close=b.close.values
    v=b.volume.values
    history=slice(i-D+1-lag,i-lag+1)
    spot_volume=spot.volume.values[history]
    if not ((spot_volume>0).all() and (v[history]>0).all()):
        return None
    out={}
    for n in (1,3,12,36,72,288):
        out[f'ret{n}']=10000*(close[i]/close[i-n]-1)
    for n in (3,12,72):
        start=i-n+1
        top=max(b.high.values[start:i+1])
        bottom=min(b.low.values[start:i+1])
        out[f'loc{n}']=(2*close[i]-top-bottom)/max(1.e-8,top-bottom)
        changes=np.diff(np.log(close[i-n:i+1]))*10000
        out[f'rms{n}']=math.sqrt(np.mean(changes**2))
        out[f'volume{n}']=math.log(v[start:i+1].mean()/v[i-D+1:i+1].mean())
    phase=2*math.pi*((b.t.iat[i]//STEP)%D)/D
    out.update(day_sin=math.sin(phase),day_cos=math.cos(phase))
    p=10000*np.log(close[history]/spot.close.values[history])
    out.update(spread=p[-1],spread_delta=p[-1]-p[-2],
               fast_slow=p[-3:].mean()-p[-12:].mean(),hour_six=p[-12:].mean()-p[-72:].mean(),
               deviation=p[-1]-p.mean())
    return {name:round(value,6) for name,value in out.items()}


def verify_prediction(r,b,spot,m):
    for lag in (1,2):
        values=raw_row(b,spot,r.i,lag)
        assert getattr(r,f'available{lag}')==(values is not None)
        for name in (('price','basis') if lag==1 else ('basis10',)):
            if values is None:
                assert getattr(r,name)==r.v23
                continue
            head=m['price' if name=='price' else 'basis']
            z=[max(-5,min(5,(values[key]-avg)/scale)) for key,avg,scale in
               zip(head['fields'],head['mean'],head['scale'])]
            logits=[intercept+sum(w*v for w,v in zip(coef,z))
                    for intercept,coef in zip(head['intercept'],head['coef'])]
            for label,logit in zip(('up','down'),logits):
                assert abs(getattr(r,name+'_'+label)-1/(1+math.exp(-logit)))<2.e-7
            assert getattr(r,name)==(int(np.sign(logits[0]-logits[1])) or r.v23)


def event(x,i,k,minutes,delay):
    c=x[i,4]
    direction,j,sign=legacy['first_events'](x,i,c)
    if j<3 or direction==0 or delay>=90:
        return 0
    lower=(j-1)*STEP
    if j==3 or sign==2:
        bars=minutes[k,int(x[i,0])+lower]
        assert len(bars)==5
        expected=x[i+j,1:5]
        actual=[bars.open.iat[0],bars.high.max(),bars.low.min(),bars.close.iat[-1]]
        np.testing.assert_allclose(expected,actual,atol=1.e-8,rtol=0)
        for z in bars.itertuples():
            up=z.high-c>=c*.0025-1.e-8
            down=c-z.low>=c*.0025-1.e-8
            if up or down:
                sign=2 if up and down else (1 if up else -1)
                lower=z.t-x[i,0]
                break
        else:
            raise ValueError('missing touch')
    return sign if lower>=(600+delay)*1000 and sign==direction else 0


def check_path(x,r,mark,rates):
    status,_,trade=legacy['audit_path'](x,r.i,r.side,r.t)
    assert status==r.status and r.fill==bool(trade)
    if not trade:
        assert np.isnan(r.net)
        return
    entry,end,price,reason=trade
    assert entry==r.entry and abs(price-r.exit)<1.e-8 and reason==r.exit_kind
    ratio=price/entry-1
    net=r.side*ratio*10000.001-7*(2+ratio)
    stress=r.side*ratio*10000.005-15*(2+ratio)
    assert abs(net-r.net)<1.e-7 and abs(stress-r.stress)<1.e-7
    if rates is not None:
        for stamp in range(((r.t+STEP)//SLOT+1)*SLOT,end+1,SLOT):
            row=rates.loc[stamp]
            level=row.mark if np.isfinite(row.mark) else mark.loc[stamp]
            cost=-r.side*row.rate*level*1.e4/entry
            net+=cost
            stress+=cost
        assert abs(net-r.funded)<1.e-7 and abs(stress-r.stress_funded)<1.e-7


def compare(group,summary,paired,answers):
    y,k=group.year.iat[0],group.venue.iat[0]
    select=summary[(summary.year==y)&(summary.venue==k)]
    for schedule in ('original','all'):
        g=group[group.original] if schedule=='original' else group
        valid=answers.loc[g.i]
        counts={}
        for method in RULES:
            sides=g[method].to_numpy()
            hits=valid[15].values==sides
            counts[method]=hits
            assert set(sides)<=set(SIDES)
            rows=select[(select.schedule==schedule)&(select.rule==method)]
            for r in rows.itertuples():
                mask=sides==r.side if r.side else np.ones(len(sides),bool)
                assert (r.alerts,r.hit,r.hit89,r.hit90)==(sum(mask),sum(hits&mask),
                    sum((valid[89].values==sides)&mask),0)
        for r in paired[(paired.year==y)&(paired.venue==k)&(paired.schedule==schedule)].itertuples():
            delta=counts[r.candidate].astype(int)-counts[r.control].astype(int)
            assert (r.corrected,r.broken)==(sum(delta==1),sum(delta==-1))
            assert abs(r.delta-delta.mean())<1e-12
            if r.level>.96:
                n=np.zeros((10000,90),dtype=np.int16)
                starts=np.random.default_rng(2312).integers(0,90,(10000,13))
                for d in range(90):
                    np.add.at(n,(np.arange(10000),(starts[:,d//7]+d%7)%90),1)
                day=g.i.to_numpy()//D-275
                gains=n@np.bincount(day,weights=delta,minlength=90)
                sizes=n@np.bincount(day,minlength=90)
                np.testing.assert_allclose(np.quantile(gains/sizes,[.025/6,1-.025/6]),[r.low,r.high],atol=1e-12)


def run(folder,out):
    required()
    verify('PREDICTIONS.sha256')
    check_archives()
    reader=lambda path:pd.read_csv(path,float_precision='round_trip')
    forecast=reader(HERE/'predictions/calls.csv')
    paths=reader(folder/'paths.csv.gz')
    summary=reader(folder/'summary.csv')
    paired=reader(folder/'paired.csv')
    minutes=dict(tuple(reader(BASE/'frequency/prices/bars.csv').groupby(['venue','parent'])))
    result=[]
    for (y,k),g in forecast.groupby(['year','venue']):
        b,spot=read(y,k,END)
        x=b.values
        m=json.loads((HERE/'weights'/f'{k}{y}.json').read_text())
        assert m['fit_end']<b.t.iat[TRAIN] and m['cal_end']<b.t.iat[CAL]<=g.t.min()
        old=json.loads(((BASE/'prior' if y==2024 else BASE)/f'locked/{k}{y}.json').read_text())['V23']
        answers=[]
        for r in g.itertuples():
            assert r.t==b.t.iat[r.i]
            verify_prediction(r,b,spot,m)
            answers.append([event(x,r.i,k,minutes,d) for d in (15,89)])
        for r in g[g.original].iloc[::10].itertuples():
            arr=features(b.iloc[r.i-D:r.i+1].reset_index(drop=True)).values[-1:]
            p=probability(old['heads']['direction'],arr)[0]
            assert r.early==(int(np.sign(p[2]-p[0])) or r.v23)
        compare(g,summary,paired,pd.DataFrame(answers,index=g.i,columns=[15,89]))
        if y==2026:
            market,rates=read_market(k)
            mark=market.set_index('t').mark
        else:
            mark=rates=None
        legs=paths[(paths.year==y)&(paths.venue==k)]
        assert set(zip(legs.i,legs.side))=={(i,s) for i in g.i for s in SIDES}
        for r in legs.itertuples():
            check_path(x,r,mark,rates)
        result.append(dict(year=y,venue=k,rows=len(g),original=g.original.sum(),paths=len(legs)))
    pd.DataFrame(result).to_csv(out,index=False,mode='x')
    print(sum(a['rows'] for a in result),'direction timestamps verified')


if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('folder',type=Path)
    p.add_argument('out',type=Path)
    args=p.parse_args()
    run(args.folder,args.out)
