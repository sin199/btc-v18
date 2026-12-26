"""Standalone attribution for the 665 original alarms only. Stop on any missing public reference."""
from pathlib import Path
import sys
import pandas as pd

from spot.delay.measure import input_data, policies, PACK
from spot.delay.attribution import alternate, groups
from spot.judgment import SIDES
from spot.source import require


def run(cache,out):
    f,(q,fee) = input_data(cache,'hour')
    require(len(f)==665 and (q['in_any']>0).all() and (q['out_any']>0).all(),'incomplete original clock')
    report,detail = [],[]
    for key,(s,ok) in policies(f).items():
        for d in (180,360):
            x = alternate(q['in_any'][ok],q['out_any'][ok],s[ok],fee[ok],d)
            df = x.assign(t=f.t.values[ok],model=key,sign=s[ok],anchor=d)
            detail.append(df)
            for label,value in SIDES:
                a = df[df.sign==value] if value else df
                if len(a):
                    report.append(dict(model=key,anchor=d,side=label,n=len(a),right=a.right_ref.sum(),**groups(a)))
    out.mkdir()
    pd.concat(detail).to_csv(out/'ledger.csv.gz',index=False,float_format='%.14g',compression=PACK)
    summary = pd.DataFrame(report)
    summary.to_csv(out/'summary.csv',index=False,float_format='%.14g')
    print(summary[summary.model=='B_on_B'][
        'anchor side n joint_changed entry_changed finish_changed entry_only finish_only either combined_only robust never'.split()
    ].to_string(index=False))


if __name__=='__main__':
    run(*map(Path,sys.argv[1:]))
