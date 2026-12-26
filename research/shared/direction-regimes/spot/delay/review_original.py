"""Enumerate all 181 x 181 entry and terminal price combinations with another quote index."""
from hashlib import sha256
from pathlib import Path
import json
import sys

import numpy as np
import pandas as pd

from spot.delay.verify import HERE, S, prices, families
from spot.verify_score import close

PATH = HERE/'original_results'


def arrays(cache):
    f = pd.read_csv(S/'quality/locked/decisions.csv').set_index('t')
    tape = prices(cache,S/'prints',f,2170)
    begin, end = tape['in_any'], tape['out_any']
    assert len(f)==665 and (begin>0).all() and (end>0).all()
    quotes = pd.read_csv(S/'prints/results/quote.csv.gz')
    fee = quotes[quotes.lag==180].set_index('t').loc[f.index,'funding_usdt'].values
    cross = np.empty((len(f),2),int)
    for i,(x,y) in enumerate(zip(begin,end,strict=True)):
        full = y[None,:]-x[:,None]
        cross[i] = [np.sum(full>0), np.sum(full<0)]
    return f,begin,end,fee,cross


def checks(cache,out):
    if not __debug__:
        raise RuntimeError('enable assertions')
    for label in ['ORIGINAL_CODE','ORIGINAL_RESULTS','ATTRIBUTION_CODE']:
        for line in (S/(label+'.sha256')).read_text().splitlines():
            h,rel = line.split()
            assert sha256((S/rel).read_bytes()).hexdigest()==h
    f,begin,end,fee,cross = arrays(cache)
    detail = pd.read_csv(PATH/'ledger.csv.gz')
    summary = pd.read_csv(PATH/'summary.csv')
    families_checked = families(f)
    assert len(detail)==2*sum(sum(mask) for _,mask in families_checked.values())
    group_count = 0
    for (model,ref),block in detail.groupby(['model','anchor']):
        direction,mask = families_checked[model]
        sign = direction[mask]
        rows = np.flatnonzero(mask)
        np.testing.assert_array_equal(block.sign,sign)
        np.testing.assert_array_equal(block.t,f.index[mask])
        count = cross[rows,(sign<0).astype(int)]
        np.testing.assert_array_equal(block.robust,count==181*181)
        np.testing.assert_array_equal(block.never,count==0)
        s = sign[:,None]
        a,b = begin[mask],end[mask]
        fixed = ref-180
        ordinary = (s*(b-a)>0)
        base = ordinary[:,fixed]
        np.testing.assert_array_equal(block.right_ref,base)
        changed = {}
        for name,x,y in [('joint',a,b),('entry',a,b[:,[fixed]]),('finish',a[:,[fixed]],b)]:
            right = np.sign(y-x)==s
            changed[name] = right.any(1) & ~right.all(1)
            np.testing.assert_array_equal(block[name+'_change'],changed[name])
            np.testing.assert_array_equal(block[name+'_count'],right.sum(1))
            for level,key in [(7,'net_bp'),(15,'stress_bp')]:
                cost = (s*(y-x)*1.e4 - s*fee[mask,None]*1.e6 - level*(x+y))/x
                close(block[name+'_'+key],cost.mean(1))
        for item in summary[(summary.model==model)&(summary.anchor==ref)].itertuples():
            group_count+=1
            side = dict(all=0,long=1,short=-1)[item.side]
            use = sign==side if side else np.ones(len(sign),bool)
            assert use.sum()==item.n and base[use].sum()==item.right
            for key,flags in changed.items():
                assert (flags&use).sum()==getattr(item,key+'_changed')
                assert (flags&use&~base).sum()==getattr(item,key+'_gained')
                assert (flags&use&base).sum()==getattr(item,key+'_lost')
                close(block.loc[use,key+'_count'].sum()/(181*item.n),getattr(item,key+'_rate'))
                for fee_name in ['net_bp','stress_bp']:
                    column = key+'_'+fee_name
                    close(block.loc[use,column].mean(),getattr(item,column))
            labels = changed['entry'].astype(int)+2*changed['finish'].astype(int)
            totals = np.bincount(labels[use&changed['joint']],minlength=4)
            np.testing.assert_array_equal(totals,[item.combined_only,item.entry_only,item.finish_only,item.either])
            assert (item.robust,item.never)==((count[use]==32761).sum(),(count[use]==0).sum())
    assert group_count==len(summary)==40
    report = dict(clock='original',alarms=len(f),combinations_per_alarm=181**2,price_pairs=len(f)*181**2,
                  groups=group_count,attribution_rows=len(detail),unpriced=0)
    with out.open('x') as f:
        json.dump(report,f,sort_keys=True,indent=2)
        f.write('\n')
    print(report)


if __name__=='__main__':
    checks(*map(Path,sys.argv[1:]))
