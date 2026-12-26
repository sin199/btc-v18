"""Derive past-only predictors and a separate file of matured training targets."""
import csv
from hashlib import sha256
from pathlib import Path
import sys
import numpy as np
import pandas as pd
from market import read, START, MIN
from inputs import cents
from tape.source import DAY, WIDTH, TRAIN_STOP, TEST, HERE, calls, segments

OFFSETS = (150, 1950, 330, 2130)
SAMPLE = 90
TIMEOUT = 10


def seconds(folder,manifest,table,fit_only=False):
    """Column order is first ms, open/high/low/close cents, buyer/seller lots, print count.
    An absent archive is -1, a second without a trade in a verified archive is 0.
    For model building no post-90s test observations are returned.
    """
    windows = segments(table.t)
    values = np.full((len(table),WIDTH,8),-2,dtype='<i8')
    stops = np.full(len(table),WIDTH)
    if fit_only:
        stops[table.t.to_numpy()+(OFFSETS[-1]+TIMEOUT)*1000>TRAIN_STOP]=SAMPLE
    with manifest.open() as fp,(HERE/'sources.csv').open() as index:
        rows = list(csv.DictReader(fp))
        sources = list(csv.DictReader(index))
    assert [r['day'] for r in rows]==sorted(windows)==[r['day'] for r in sources]
    for r,s in zip(rows,sources):
        day=r['day']
        assert r['sha256']==s['sha256'] and r['status'] in ('ok','no_zip','no_checksum')
        assert int(r['id_gaps'])==0, (day,'inspect missing aggregate identifiers')
        block=np.load(folder/(day+'.npy'),allow_pickle=False)
        assert block.dtype==np.dtype('<i8') and sha256(block.tobytes()).hexdigest()==r['seconds_sha256']
        pos=0
        for a,b,j,ix in windows[day]:
            n=min(b-a,max(0,stops[j]-ix))
            values[j,ix:ix+n]=block[pos:pos+n]
            pos+=b-a
        assert pos==len(block)
    valid=np.arange(WIDTH)[None,:]<stops[:,None]
    assert np.all((values[:,:,0]!=-2)==valid)
    if fit_only:
        assert not (values[table.t>=TEST,SAMPLE:,0]!=-2).any()
    return values


def fill(data,offset):
    sample=data[:,offset:offset+TIMEOUT]
    assert sample.shape[1]==TIMEOUT and not (sample[:,:,0]==-2).any()
    at=(sample[:,:,0]>0)
    first=np.argmax(at,axis=1)
    chosen=sample[np.arange(len(sample)),first,:2]
    ok=at.any(axis=1)&(sample[:,:,0]>=0).all(axis=1)
    return np.where(ok[:,None],chosen,0)


def prior_close(raw,table):
    candles=read(raw,'perp')
    i=table.i.values-1
    assert np.array_equal(candles[i,0]+MIN,table.t)
    assert (candles[i,5]>0).all() and (START+i*MIN==candles[i,0]).all()
    return cents(candles[i,4])


def make_inputs(table,x,previous):
    assert x.shape==(len(table),90,8) and (previous>0).all()
    out=table[['t','G','screen','direction']].copy()
    out['previous']=previous
    ready=(x[:,:,0]>=0).all(axis=1)
    for a,b in [(0,60),(60,90)]:
        chunk=x[:,a:b]
        found=chunk[:,:,0]>0
        ready&=found.any(axis=1)
        last=b-a-1-np.argmax(found[:,::-1],axis=1)
        out[f'close{b}']=chunk[np.arange(len(x)),last,4]
        for j,name in [(5,'buy'),(6,'sell')]:
            out[name+str(b-a)]=chunk[:,:,j].sum(1)
    out['ready']=ready.astype(int)
    out.loc[~ready,['buy60','sell60','buy30','sell30','close60','close90']]=0
    return out


def labels(f,values):
    times=f.t.values
    rows=np.flatnonzero((times+(OFFSETS[-1]+TIMEOUT)*1000<=TRAIN_STOP)&f.ready.eq(1).values)
    train=f.iloc[rows][['t']].copy()
    for d in OFFSETS:
        m,p=fill(values[rows],d).T
        assert (m<TRAIN_STOP).all()
        train[f'ms{d}']=m
        train[f'p{d}']=p
    complete=train[[f'p{d}' for d in OFFSETS]].min(axis=1)>0
    train=train.loc[complete].copy()
    diff1=train.p1950-train.p150
    diff2=train.p2130-train.p330
    train['up']=((diff1>0)&(diff2>0)).astype(int)
    train['down']=((diff1<0)&(diff2<0)).astype(int)
    return train


def run(folder,manifest,raw,out):
    table=calls()
    x=seconds(folder,manifest,table,fit_only=True)
    f=make_inputs(table,x[:,:SAMPLE],prior_close(raw,table))
    train=labels(f,x)
    out.mkdir()
    f.to_csv(out/'inputs.csv',index=False)
    train.to_csv(out/'train.csv',index=False)
    print('train',len(train),'latest timestamp',train.ms2130.max(),'test',f.t.ge(TEST).sum(),
          'eligible',f[f.t>=TEST].ready.sum())


if __name__=='__main__':
    assert __debug__
    run(*map(Path,sys.argv[1:]))
