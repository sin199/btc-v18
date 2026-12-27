"""Alternate audit. Parse public minutes as decimals, scan one candle at a time, solve by Newton."""
import csv
from decimal import Decimal
from datetime import datetime,timezone
from hashlib import sha256
import json
from pathlib import Path
import sys
from zipfile import ZipFile
import numpy as np
import pandas as pd
from scipy.special import expit
from near.archive import check,pinned
from spot.source import pinned as archive_input

ROOT=Path(__file__).resolve().parent
MINUTE=60000
D=86400000
NAMES='ret15 flow15 ret1 flow1 location15 location1 pressure'.split()


def epoch(s):
    return int(datetime.fromisoformat(s).replace(tzinfo=timezone.utc).timestamp())*1000


BASE=epoch('2021-07-01')
UNTIL=epoch('2026-12-01')


def fixed(x,scale):
    q=Decimal(x.decode('ascii'))*scale
    value=int(q)
    if value!=q:
        raise ValueError('non-integral market field')
    return value


def raw(cache):
    market=np.empty(((UNTIL-BASE)//MINUTE,6),dtype=np.int64)
    row=0
    with pinned('sources.csv').open() as records:
        for info in csv.DictReader(records):
            if info['tag']!='perp' or not '2021-07'<=info['month']<='2026-11':
                continue
            file=cache/('perp-'+info['month']+'.zip')
            check(sha256(file.read_bytes()).hexdigest()==info['sha256'],'source')
            with ZipFile(file) as batch,batch.open(Path(info['url']).stem+'.csv') as f:
                for j,line in enumerate(f):
                    if j==0 and not line[:1].isdigit():
                        continue
                    x=line.split(b',')
                    t=BASE+row*MINUTE
                    if int(x[0])!=t or int(x[6])!=t+59999:
                        raise ValueError('grid')
                    market[row]=[fixed(x[i],100) for i in [1,2,3,4]]+[fixed(x[5],1000),fixed(x[9],1000)]
                    row+=1
    check(row==len(market),'raw extent')
    return market


def historical_inputs(w):
    check(w.shape==(16,6),'can access exactly sixteen known candles')
    def loc(a):
        hi=max(a[:,1])
        lo=min(a[:,2])
        return 2*(a[-1,3]-lo)/(hi-lo)-1 if hi!=lo else 0.
    before=w[:15]
    recent=w[-1]
    r=(before[-1,3]/before[0,0]-1)*10000
    u=(recent[3]/recent[0]-1)*10000
    v=sum(before[:,4])
    flow=2*sum(before[:,5])/v-1 if v else 0.
    b=2*recent[5]/recent[4]-1 if recent[4] else 0.
    ok=min(w[:,4])>0 and max(before[-10:,1])*1000<=min(before[-10:,2])*1002
    return [r,flow,u,b,loc(before),loc(w[-1:]),min(5.,recent[4]/(v/15))*b if v else 0.],bool(ok)


def outcomes_at(m):
    a=int(m[0,0])
    e=(int(m[30,0])>a)-(int(m[30,0])<a)
    hi=(a*1002+999)//1000
    lo=(a*998)//1000
    for candle in m[:30]:
        up,down=int(candle[1])>=hi,int(candle[2])<=lo
        if up or down:
            return e,int(up)-int(down),int(up and down)
    return e,0,0


def solve(x,y):
    """Match the two weighted trials by their mean. Penalize slopes, never the intercept."""
    a=np.column_stack([np.ones(len(x)),x])
    reg=np.diag([0.]+[100.]*x.shape[1])
    b=np.zeros(a.shape[1])
    for j in range(40):
        p=expit(a@b)
        score=a.T@(p-y)+reg@b
        if abs(score).max()<1e-9:
            return b
        curvature=a.T@((p*(1-p))[:,None]*a)+reg
        b-=np.linalg.solve(curvature,score)
    raise ValueError('alternate fit convergence')


def expected_clocks(panel):
    if panel=='H':
        s=pd.read_csv(archive_input('tape/locked/inputs.csv')).query('screen==1')
        return dict(zip(s.t,s.direction,strict=True))
    s=pd.read_csv(ROOT.parent/'premium/locked/actions.csv.gz').query('P_act==1')
    return dict(zip(s.t,np.sign(s.P),strict=True))


def bounds(block):
    begin=datetime.fromtimestamp(block/1000,timezone.utc)
    check(begin.day==1 and begin.month in [6,12],'calendar')
    return int(begin.replace(month=begin.month-4).timestamp()*1000)


def audit(cache,dest):
    market=raw(cache)
    fixed_votes=pd.read_csv(ROOT/'locked/votes.csv.gz',float_precision='round_trip')
    tr=pd.read_csv(ROOT/'locked/training.csv.gz',float_precision='round_trip')
    fits=json.loads((ROOT/'locked/fits.json').read_text())
    for p in ('H','P'):
        ref=fixed_votes[fixed_votes.panel==p]
        check(ref.t.is_unique and dict(zip(ref.t,ref.O,strict=True))==expected_clocks(p),'frozen reference')
    checked=assigned=models=ties=rounding=0
    maxerr=maxfeatures=0.
    for f in fits:
        p,ts=f['panel'],f['block']
        step,offset=(30,0) if p=='H' else (15,7)
        examples=[]
        hist=tr[(tr.panel==p)&(tr.block==ts)]
        scheduled=0
        excluded=0
        a=bounds(ts)
        check(a==f['start'],'history start')
        while a<ts-D:
            start=a+offset*MINUTE
            a+=step*MINUTE
            if start+37*MINUTE>ts-D:
                continue
            scheduled+=1
            i=(start-BASE)//MINUTE
            row,available=historical_inputs(market[i-15:i+1])
            if not available:
                continue
            if min(market[i+1:i+37,4])==0:
                excluded+=1
                continue
            labels=outcomes_at(market[i+3:i+34])+outcomes_at(market[i+6:i+37])
            examples.append((start,row,labels))
        check((len(examples),scheduled,excluded)==(f['used'],f['total'],f['excluded']),'row counts')
        check(hist.t.tolist()==[r[0] for r in examples] and hist.t.max()+37*MINUTE==f['latest_label_close'],'history')
        y=np.array([r[2] for r in examples])
        check(np.array_equal(y,hist[['E3','J3','tie3','E6','J6','tie6']].values),'labels')
        ties+=int(y[:,[2,5]].sum())
        x=np.array([r[1] for r in examples])
        maxfeatures=max(maxfeatures,float(np.max(abs(hist[NAMES].values-x))))
        center=x.mean(0)
        scale=np.sqrt(np.mean((x-center)**2,axis=0))
        check(np.allclose(center,f['mean'],rtol=0,atol=1e-9) and
              np.allclose(scale,f['std'],rtol=0,atol=1e-9),'moments')
        x=(x-center)/scale
        vote=fixed_votes[(fixed_votes.panel==p)&(fixed_votes.block==ts)].copy()
        use=[]
        for v in vote.itertuples():
            date=datetime.fromtimestamp(v.t/1000,timezone.utc)
            left=epoch(f'{date.year if date.month>=6 else date.year-1}-{6 if 6<=date.month<=11 else 12:02d}-01')
            bucket='early' if v.t<epoch('2023-12-01') else ('recent' if v.t>=epoch('2026-06-01') else 'primary')
            check(left==ts and v.window==bucket and v.t%(step*MINUTE)==offset*MINUTE,'test clocks')
            i=(v.t-BASE)//MINUTE
            z,ok=historical_inputs(market[i-15:i+1])
            check(ok==bool(v.valid),'available')
            use.append(z)
        features=np.asarray(use)
        maxfeatures=max(maxfeatures,float(np.max(abs(vote[NAMES].values-features))))
        design=np.c_[np.ones(len(vote)),(features-center)/scale]
        for name,j in [('E',0),('J',1)]:
            heads=np.array([solve(x,(y[:,[j,j+3]]==side).mean(1)) for side in [1,-1]])
            maxerr=max(maxerr,float(np.max(abs(heads-np.array(f[name])))))
            score=np.rint(1e8*(design@(heads[0]-heads[1]))).astype('int64')
            score[vote.valid.to_numpy()!=1]=0
            rounding=max(rounding,int(abs(score-vote[name+'_score'].to_numpy()).max()))
            decision=np.where(score==0,vote.O,np.sign(score))
            check(np.array_equal(decision,vote[name]),'different vote')
            models+=2
        for col,j in [('15',0),('1',2)]:
            signs=vote.valid.to_numpy()*np.sign(features[:,j])
            check(np.array_equal(signs,vote['move'+col]) and np.array_equal(-signs,vote['reverse'+col]),'controls')
        checked+=len(examples)
        assigned+=len(vote)
    check(checked==len(tr) and assigned==len(fixed_votes) and models==64,'coverage')
    check(maxfeatures<1e-8 and maxerr<1e-6,'fit error')
    note=dict(raw_minutes=len(market),training_rows=checked,inference_rows=assigned,
              compared_sides=models,training_ambiguous_starts=ties,max_input_abs_error=maxfeatures,
              max_parameter_abs_error=maxerr,max_integer_score_difference=rounding,
              all_signs_identical=True)
    with dest.open('x') as out:
        json.dump(note,out,indent=2,sort_keys=True)
        out.write('\n')
    print(note)


if __name__=='__main__':
    audit(*map(Path,sys.argv[1:]))
