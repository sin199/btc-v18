"""Reprice alerts and distinguish eligible first events from later displacements."""
import argparse
from pathlib import Path
import subprocess
import sys
import tempfile

from grid import (np,pd,read,market,rolling_cut,D,N,F,HERE,PERIODS,utc,ROOT)
from audit09 import universe,net
from neighbor import outcomes,design,choose
from timing09 import upper_bound


def boundaries():
    # Both directions eligible for an oracle at one time, only one pair allowed.
    assert upper_bound([2],[(10,1,5,[2]),(11,-1,6,[2])],False)==1
    assert upper_bound([2],[(10,1,4,[2])],True)==0
    assert upper_bound([2],[(10,1,5,[2])],True)==1
    x = np.zeros((100,9))
    x[:,1:5] = 100
    x[22:25,4] = 100.25
    x[25:40,4] = 101
    u = universe(x,0,len(x))
    assert u[0][:3]==(25,1,22) and 19 in u[0][-1] and 22 not in u[0][-1]
    assert outcomes(x)[19,0]==1 and outcomes(x)[20,0]==0
    assert all(not 25<e<=37 for e,s,_,_ in u if s==1)
    assert np.isclose(net(100,100,-1),-14) and np.isclose(net(100,100,1),-14)
    cal = np.arange(4*D*7,dtype=float)
    obs = np.arange(3000,dtype=float)
    altered = obs.copy()
    altered[100:] = 1e6
    line = rolling_cut(cal,obs,4000)
    np.testing.assert_equal(line[:101],rolling_cut(cal,altered,4000)[:101])
    assert line[100]==np.sort(np.r_[cal,obs[:100]][-7*D:])[1000]


def prefix(k,b,flow,pred):
    y = outcomes(b)
    x = design(b,flow,True)
    valid = np.isfinite(x).all(1)
    assert (pred.last_target.dropna()<pred.loc[pred.last_target.notna(),'i']).all()
    for t in [95*D+20,275*D+23,335*D+5,int(pred.i.max())]:
        part = b[:t+1]
        u = flow[:t+1].copy()
        u[-1] = np.nan
        xp = design(part,u,True)
        yp = outcomes(part)
        np.testing.assert_allclose(xp,x[:t+1],atol=1e-10,rtol=0,equal_nan=True)
        np.testing.assert_equal(yp[:t-12],y[:t-12])
        assert choose(x,y,t,valid)==choose(xp,yp,t,np.isfinite(xp).all(1))
    assert ((pred.V20==0)|(pred.V20==pred.Direction)).all()
    assert (pred.loc[~pred.ready,'V20']==0).all()
    print(k,'prefixes, lagged volume and training horizons passed')


def prices(b,a):
    i,d = a.i.to_numpy(int),a.side.to_numpy(int)
    x,y = b[i+2,1],b[i+12,4]
    np.testing.assert_allclose(a.entry,x,rtol=1e-10)
    np.testing.assert_allclose(a.finish,y,rtol=1e-10)
    np.testing.assert_equal(a.correct.to_numpy(),(y-x)*d>0)
    np.testing.assert_equal(a.from_signal.to_numpy(),(y-b[i,4])*d>0)
    gross = (y/x-1)*d*10000
    expected = gross*(1+.0002*.0005)-7*(1+y/x)
    np.testing.assert_allclose(a.net_bp,expected,atol=1e-7,rtol=0)
    np.testing.assert_equal(a.positive.to_numpy(),expected>0)
    assert (a.hit==(a.reason=='hit')).all()


def classify_path(k,b,a):
    i,d = a.i.to_numpy(int),a.side.to_numpy(int)
    close = b[:,4]
    j = i[:,None]+np.arange(2,13)
    signed = d[:,None]*(close[j]/b[i+2,1,None]-1)
    raw = close[j]/close[j-12]-1
    threshold = .01-1e-12
    any_shock = (np.abs(raw)>=threshold).any(1)
    follows = (signed>=threshold).any(1)
    against = (signed<=-threshold).any(1)
    # Labels below are ex post diagnostics. They never alter W08 pairing.
    label = np.select([a.reason!='no_event',any_shock],['has_first','repeat_only'],'no_rolling_1pct')
    return a.assign(window=label,same_1pct=follows,adverse_1pct=against,
                    held_1pct=signed[:,-1]>=threshold,at_entry=utc_column(i+1),at_expiry=utc_column(i+12))


def utc_column(indices):
    return pd.to_datetime(1765843200000+(indices+1)*F,unit='ms',utc=True).strftime('%Y-%m-%dT%H:%MZ')


def public_check(k,b,i):
    sys.path.insert(0,str(HERE.parent/'w06-regimes'))
    from feeds import get,BN,OK,PAIR
    a = b[i-23:i+13,:6]
    start,end = int(a[0,0]),int(a[-1,0]+F)
    url = (BN+f'klines?symbol=BTCUSDT&interval=5m&startTime={start}&endTime={end-1}&limit=36'
           if k=='bn' else OK+f'market/history-candles?instId={PAIR}&bar=5m&after={end}&limit=36')
    raw = get(url)
    if k=='okx':
        assert all(r[-1]=='1' for r in raw)
    else:
        assert all(int(r[6])==int(r[0])+F-1 for r in raw)
    tape = np.asarray(raw,float)[:,:6] if k=='bn' else np.asarray(raw[::-1],float)[:,[0,1,2,3,4,6]]
    np.testing.assert_array_equal(a,tape)
    print(k,'36 public OHLCV bars identical at',utc(i))


def check(src,out,online):
    if not __debug__ or out.exists():
        raise RuntimeError('Use assertions and a new output directory')
    boundaries()
    a,e,p,s = [read(src/n) for n in ('calls.csv.gz','events.csv.gz','predictions.csv','summary.csv')]
    assert not a.duplicated(['venue','policy','i']).any()
    assert not e.duplicated(['venue','policy','e']).any()
    assert not p.duplicated(['venue','i']).any()
    tables = []
    best = a.query("period=='main' and policy=='V20' and venue=='okx'").nlargest(1,'net_bp').i.item()
    with tempfile.TemporaryDirectory() as temp:
        tape = Path(temp)/'tape.npz'
        subprocess.run([sys.executable,'-B',str(HERE/'flows.py'),str(tape)],check=True)
        with np.load(tape) as stored:
            for k in ('bn','okx'):
                b,*_ = market(k)
                prefix(k,b,stored[k][:,-1],p[p.venue==k])
                prices(b,a[a.venue==k])
                if online:
                    public_check(k,b,best)
                part = a[(a.venue==k)&(a.period=='main')&
                         a.policy.isin(['Archive','Clean','Rolling','V20','PriceClean'])]
                tables.append(classify_path(k,b,part))
                for (policy,period),events in e[e.venue==k].groupby(['policy','period']):
                    sent = a[(a.venue==k)&(a.policy==policy)&(a.period==period)]
                    assert (np.diff(sent.i)>6).all()
                    hits = events.dropna(subset=['i'])
                    assert hits.i.is_unique
                    expected = set(zip(hits.i,hits.side,hits.e,hits.early))
                    actual = sent[sent.hit]
                    assert set(zip(actual.i,actual.side,actual.e,actual.early))==expected
                    assert ((events.reason=='hit')==events.i.notna()).all()
                    assert ((events.early_reason=='hit')==events.early).all()
                    row = s[(s.venue==k)&(s.period==period)&(s.policy==policy)&(s.side==0)].iloc[0]
                    assert row.sent==len(sent) and row.events==len(events)
                    assert row.hits==len(hits) and row.unmatched==len(sent)-len(hits)
                    assert row.missed==len(events)-len(hits)
                    if not len(sent):
                        assert pd.isna(row.accuracy) and pd.isna(row.net_bp)
    out.mkdir(parents=True)
    ledger = pd.concat(tables,ignore_index=True)
    ledger.to_csv(out/'paths.csv',index=False,float_format='%.12g')
    groups = ledger.groupby(['venue','policy','window'],as_index=False)
    groups.agg(n=('i','size'),same=('same_1pct','sum'),adverse=('adverse_1pct','sum'),
               held=('held_1pct','sum'),correct=('correct','sum'),net_bp=('net_bp','mean')).to_csv(
               out/'windows.csv',index=False,float_format='%.12g')
    misses = e[e.period=='main']
    for col in ['reason','early_reason']:
        misses.groupby(['venue','policy','side',col]).size().reset_index(name='events').to_csv(out/(col+'.csv'),index=False)
    print('Verified',len(a),'alerts and',len(e),'event rows including control replays')


if __name__=='__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--input',required=True,type=Path)
    parser.add_argument('--output',required=True,type=Path)
    parser.add_argument('--online',action='store_true')
    args = parser.parse_args()
    check(args.input,args.output,args.online)
