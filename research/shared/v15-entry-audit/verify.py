"""Independent locked-rule accounting with raw OHLC and minute execution sensitivity."""
from collections import Counter
import gzip
import json
from pathlib import Path
import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
RESULT = HERE/'results'
T, F, N = 1765843200000, 300000, 105120
if not __debug__:
    raise RuntimeError('Assertions needed')


def near(a,b,tol=1e-7):
    np.testing.assert_allclose(a,b,rtol=0,atol=tol)


def raw():
    a = np.fromfile(ROOT/'binance.bin',dtype='<f8').reshape(-1,10)
    minute = np.load(ROOT/'minute.npz')
    with np.load(HERE.parent/'v22-first/inputs/minutes.npz') as supplement:
        c = minute['c'].reshape(-1,1)
        m = np.column_stack([np.round(supplement['bn']/10+c,1),c])
    folder = HERE.parent/'v22-hold/inputs'
    def tail(freq):
        rows = []
        for file in sorted(folder.glob(f'bn-swap-{freq}-*.json.gz')):
            with gzip.open(file) as stream:
                rows.extend(json.load(stream))
        r = np.asarray(rows,float)
        np.testing.assert_array_equal(r[:,0],T+N*F+np.arange(4320//freq)*freq*60000)
        return r
    end = tail(5)
    v = np.r_[minute['v'].sum(axis=1),end[:,5]]
    buy = np.r_[minute['buy'].sum(axis=1),end[:,9]]
    np.testing.assert_allclose(a[-90*288:,5],v[N-90*288:N],atol=1e-5)
    np.testing.assert_allclose(a[-90*288:,7],buy[N-90*288:N],atol=1e-5)
    b = np.vstack([a[:,1:5],end[:,1:5]])
    m = np.vstack([m,tail(1)[:,1:5]])
    five = m.reshape(-1,5,4)
    rebuilt = np.column_stack([five[:,0,0], five[:,:,1].max(axis=1),
                               five[:,:,2].min(axis=1), five[:,4,3]])
    near(b[275*288:],rebuilt[275*288:])
    return b,m,v,buy


def risks(b):
    atr, prev, out = None,None,[]
    for j in range(0,len(b),12):
        h,l,c = b[j:j+12,1].max(), b[j:j+12,2].min(), b[j+11,3]
        if prev is not None:
            tr = max(h-l,abs(h-prev),abs(l-prev))
            atr = tr if atr is None else (13*atr+tr)/14
        prev = c
        out.append(np.clip((atr or 0)/c,.005,.02))
    return out


def rates(venue):
    x = pd.read_csv(ROOT/f'codex-b/data/{venue}-funding.csv')
    end = pd.read_csv(ROOT/'codex-b/versions/last-funding.csv')
    x = pd.concat([x,end[end.venue==venue]])
    values = {round(r.ts_ms/28800000)*96:(r.rate,r.mark) for r in x.itertuples()}
    if venue=='bn':
        for r in json.loads((HERE/'funding.json').read_text()):
            values[round(r['fundingTime']/28800000)*96]=(float(r['fundingRate']),float(r['markPrice']))
    return {t-T//F:pair for t,pair in values.items()}


def recalc(candles,i,s,d,k,settle,delay=1,okx=None):
    start, end = i+1+delay,i+49
    path = candles[k*start:k*end]
    a = path[0,0]
    adverse = (path[:,2 if s==1 else 1]/a-1)*s
    favorable = (path[:,1 if s==1 else 2]/a-1)*s
    hit = np.flatnonzero((adverse <= -d+1e-13)|(favorable >= 2*d-1e-13))
    free, b, how, stamp = end,path[-1,3],'expiry',end
    if len(hit):
        h = hit[0]
        stamp = start+h/k
        free = start+h//k+1
        if adverse[h] <= -d+1e-13:
            b = s*min(s*a-d*a,s*path[h,0])
            how = 'stop'
        else:
            b = a + 2*s*d*a
            how = 'target'
    carry = 0.
    next_slot = (start//96+1)*96
    if next_slot<=stamp:
        rate,mark = settle[next_slot]
        if not np.isfinite(mark):
            mark = okx[next_slot-1,-1]
        carry = -s*10000*rate*mark/a
    def total(fee,slip):
        return s*(b/a-1)*10000 - (1+b/a)*(fee+slip) + (b/a-1)*s*fee*slip/10000 + carry
    return free,how,a,b,carry,total(5,2),total(10,5)


def check(label,frame,b,m,v,buy,atr):
    isokx = label=='okx'
    book = np.fromfile(ROOT/'okx.bin',dtype='<f8').reshape(-1,9) if isokx else None
    px = book[:,1:5] if isokx else b
    settle = rates('okx' if isokx else 'bn')
    available = {k:-1 for k in ('normal','minutes','base','delayed')}
    daily = np.zeros((30,2))
    changes = Counter()
    totals = Counter()
    for r in frame.itertuples():
        i,s = r.i,r.side
        risk = atr[(i+1)//12-1]
        tr = v[i-2:i+1].sum()
        old = [v[j-2:j+1].sum() for j in range(i-290,i-2)]
        ratio = tr/np.median(old)
        signed = s*(2*buy[i-2:i+1].sum()-tr)/tr
        flag = ratio>=1.5 and signed>0
        near([risk,ratio,signed],[r.risk,r.volume_ratio,r.signed_flow])
        fill,why,a,z,fund,net,stress = recalc(px,i,s,risk,1,settle,okx=book)
        near([a,z,fund,net,stress],[r.entry,r.exit,r.funding,r.net,r.stress])
        assert why==r.why and fill==r.free
        if label!='post':
            near([a*(1-s*risk),a*(1+2*s*risk)],[r.stop,r.target])
            assert bool(r.signal_flow_volume)==flag
        expect = 'trade' if flag and i+1>=available['normal'] else 'occupied' if flag else 'skip'
        assert r.status==expect
        def add(k,free,pl):
            available[k] = free
            changes[k]+=1
            totals[k]+=pl/10
        if expect=='trade':
            add('normal',fill,net)
            totals['stress']+=stress/10
            daily[r.day%30,0]+=net/10
        if flag and not isokx and i+1>=available['minutes']:
            minute = recalc(m,i,s,risk,5,settle)
            add('minutes',minute[0],minute[5])
            if minute[1]!=why or abs(minute[5]-net)>1e-7:
                changes['diff']+=1
        if flag and i+1>=available['delayed']:
            late = recalc(px,i,s,risk,1,settle,delay=2,okx=book)
            add('delayed',late[0],late[5])
        if i+1>=available['base']:
            add('base',fill,net)
            daily[r.day%30,1]+=net/10
    if label in ('bn','refit','okx'):
        verdict = pd.read_csv(RESULT/'verdict.csv')
        vals = verdict[verdict.source==label].set_index('case')
        for key,target in [('normal','selected'),('delayed','delayed'),('base','unfiltered')]:
            assert changes[key]==vals.loc[target,'n']
            near(totals[key],vals.loc[target,'total'])
        near(totals['stress'],vals.loc['selected','stress'])
    if not isokx:
        assert changes['diff']==0 and changes['normal']==changes['minutes']
        near(totals['minutes'],totals['normal'])
    if label in ('full','post'):
        sheet = pd.read_csv(RESULT/'extended.csv')
        vals = sheet[sheet.period==label].set_index('rule')
        for key,target in [('normal','locked'),('base','all')]:
            assert changes[key]==vals.loc[target,'n']
            near(totals[key],vals.loc[target,'total'])
        near(totals['stress'],vals.loc['locked','stress'])
    if label=='bn':
        day = pd.read_csv(RESULT/'daily.csv')
        near(daily,day[['candidate','base']].to_numpy())
        starts = np.random.default_rng(15021).integers(30,size=(10000,10))
        count = sum(np.eye(30)[(starts+j)%30].sum(axis=1) for j in range(3))
        spread = np.column_stack([daily[:,0],daily[:,0]-daily[:,1]])
        ci = np.quantile(count@spread/30,[.0125,.9875],axis=0)
        near(ci.T,pd.read_csv(RESULT/'intervals.csv')[['lower','upper']].to_numpy())
    print(label,'filled',changes['normal'],'USDT',round(totals['normal'],4),
          'minute changes',changes['diff'] if not isokx else 'not checked',
          'minute USDT',round(totals['minutes'],4) if not isokx else 'not checked')


if __name__=='__main__':
    b,m,v,buy = raw()
    atr = risks(b)
    for name in ('bn','refit','okx','full','post'):
        namefile = 'post.csv' if name=='post' else name+'-signals.csv'
        check(name,pd.read_csv(RESULT/namefile),b,m,v,buy,atr)
    print('Independent checks passed')
