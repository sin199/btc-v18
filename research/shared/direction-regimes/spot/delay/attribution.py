"""Mechanics of moving the start and the grading time. Does not choose alerts or exit rules."""
from pathlib import Path
import sys

import numpy as np
import pandas as pd

from spot.delay.measure import input_data, policies, PACK
from spot.judgment import SIDES
from spot.source import require


def stats(a,b,side,fee):
    s = side[:,None]
    hit = s*(b-a)>0
    bp = 1e4*s*(b-a-100*fee)/a
    return hit,np.mean(bp-7*(1+b/a),axis=1),np.mean(bp-15*(1+b/a),axis=1)


def alternate(a,b,s,fee,anchor):
    require((a>0).all() and (b>0).all() and (s!=0).all(), 'missing price or direction')
    require(a.shape==b.shape and a.shape[1]==181,'clock')
    i = anchor-180
    ordinary = stats(a,b,s,fee)
    change_start = stats(a,b[:,i:i+1],s,fee)
    change_end = stats(a[:,i:i+1],b,s,fee)
    yes = ordinary[0][:,i]
    out = {'right_ref':yes.astype(int)}
    for tag, (score,net,stress) in [('joint',ordinary),('entry',change_start),('finish',change_end)]:
        require(np.array_equal(yes,score[:,i]),'unequal anchors')
        out[tag+'_change'] = (score!=yes[:,None]).any(1).astype(int)
        out[tag+'_count'] = score.sum(1)
        out[tag+'_net_bp'] = net
        out[tag+'_stress_bp'] = stress
    paid, terminal = s[:,None]*a,s[:,None]*b
    out['robust'] = (terminal.min(1)>paid.max(1)).astype(int)
    out['never'] = (terminal.max(1)<=paid.min(1)).astype(int)
    return pd.DataFrame(out)


def groups(rows):
    cols = {}
    for key in ['joint','entry','finish']:
        moved = rows[key+'_change']==1
        cols[key+'_changed'] = moved.sum()
        cols[key+'_gained'] = (moved & (rows.right_ref==0)).sum()
        cols[key+'_lost'] = (moved & (rows.right_ref==1)).sum()
        cols[key+'_rate'] = rows[key+'_count'].mean()/181
        for level in ['net','stress']:
            k = key+'_'+level+'_bp'
            cols[k] = rows[k].mean()
    altered = rows[rows.joint_change==1]
    for k,u,v in [('entry_only',1,0),('finish_only',0,1),('either',1,1),('combined_only',0,0)]:
        cols[k] = ((altered.entry_change==u) & (altered.finish_change==v)).sum()
    cols['robust'] = rows.robust.sum()
    cols['never'] = rows.never.sum()
    return cols


def run(cache,shift,out):
    summary,ledger = [],[]
    for label,folder in [('hour',cache),('quarter',shift)]:
        f,(q,fee) = input_data(folder,label)
        for k,(s,mask) in policies(f).items():
            if not mask.any():
                continue
            for delay in [180,360]:
                key = dict(clock=label,model=k,anchor=delay)
                calculations = alternate(q['in_any'][mask],q['out_any'][mask],s[mask],fee[mask],delay)
                detail = calculations.assign(**key,t=f.t.values[mask],sign=s[mask])
                ledger.append(detail)
                for name,z in SIDES:
                    cohort = detail if not z else detail[detail.sign==z]
                    if len(cohort):
                        summary.append(dict(**key,side=name,n=len(cohort),right=cohort.right_ref.sum(),
                                            **groups(cohort)))
    out.mkdir()
    pd.concat(ledger).to_csv(out/'ledger.csv.gz',index=False,float_format='%.14g',compression=PACK)
    frame = pd.DataFrame(summary)
    frame.to_csv(out/'summary.csv',index=False,float_format='%.14g')
    print(frame.query("model=='B_on_B' or (model=='F' and side=='all')")[
        'clock model side anchor n joint_changed entry_changed finish_changed entry_only finish_only either combined_only robust never'.split()
    ].to_string(index=False))


if __name__=='__main__':
    run(*map(Path,sys.argv[1:]))
