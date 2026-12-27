"""Look for first-passage errors using one-minute highs and lows without assuming intrabar order."""
from pathlib import Path
import sys
import numpy as np
import pandas as pd
from ..audit_clock import MS, CUT, LO, raw_rows, exact
from ..files import HERE,check,dump,csv,require_files


def compare(klines,i,entry,second,side):
    if entry==0:
        return 'no_entry',-1,0
    for j in range(30):
        hi,lo=klines[i+j]
        if not hi:
            continue
        plus=(hi-entry)*500>=entry
        minus=(entry-lo)*500>=entry
        if not (plus or minus):
            continue
        if second//60!=j:
            return 'different_minute',j,int(plus)-int(minus)
        if plus and minus:
            return ('minute_ambiguous' if side else 'both_ambiguous'),j,0
        y=1 if plus else -1
        return ('same_first' if y==side else 'different_side'),j,y
    return ('same_none' if second<0 else 'not_in_minute_file'),-1,0


def load(cache):
    k=np.zeros(((CUT[-1]-LO)//MS,2),dtype=np.int64)
    for i,(_,r) in enumerate(raw_rows(cache,['perp'])):
        check(int(r[0])==LO+i*MS,'UTC')
        if int(r[8])>0:
            k[i]=[exact(r[2],100),exact(r[3],100)]
    return k


def run(cache,out):
    require_files('FIRST_RESULTS')
    out.mkdir()
    k=load(cache)
    data=pd.read_csv(HERE/'first/results/states.csv.gz')
    fields=['window','t','lag','entry','hit_sec','first_side']
    points=data[fields].drop_duplicates().sort_values(['t','lag'])
    check(not points.duplicated(['t','lag']).any(),'inconsistent source')
    rows=[]
    for w,t,d,entry,secs,side in points.itertuples(index=False,name=None):
        check(d in (180,360),'unexpected fractional minute')
        i=(t-LO)//MS+d//60
        result=compare(k,i,entry,secs,side)
        rows.append((w,t,d,entry,secs,side,*result))
    tbl=pd.DataFrame(rows,columns=fields+['match','minute','ohlc_side'])
    csv(tbl,out/'audit.csv.gz')
    counts=tbl.groupby(['window','lag','match']).size().rename('n').reset_index()
    csv(counts,out/'counts.csv')
    different=tbl[~tbl.match.isin(['same_first','same_none','minute_ambiguous','both_ambiguous'])]
    csv(different,out/'exceptions.csv')
    # Reconstruct each original classification and transition from the prices.
    signs=data.direction.to_numpy()
    live=(data.entry.to_numpy()!=0)&(signs!=0)
    touched=data.hit_sec.to_numpy()>=0
    y=signs*data.first_side.to_numpy()
    expected=np.full(len(signs),'unknown',object)
    expected[live&~touched]='none'
    for delta,label in [(-1,'opposite'),(0,'tie'),(1,'same')]:
        expected[live&touched&(y==delta)]=label
    check(np.array_equal(expected,data.state),'first counts')
    summary=pd.read_csv(HERE/'first/results/summary.csv').query("control=='original'")
    for row in summary.itertuples():
        mask=(data.window==row.window)&(data.model==row.model)&(data.lag==row.lag)
        if row.side!='all':
            mask&=(signs==({'long':1,'short':-1}[row.side]))
        sub=data.loc[mask]
        check(len(sub)==row.n,'first denominator')
        for label in ['same','opposite','none','tie','unknown']:
            check(getattr(row,label)==int((expected[mask]==label).sum()),'first '+label)
        change=(sub.end-sub.entry)*sub.direction
        won=change>0
        lost=change<0
        both=sub.end.gt(0)&sub.entry.gt(0)
        check(row.lost_direction==sum(sub.state.eq('same')&both&lost),'lost direction')
        check(row.recovered==sum(sub.state.eq('opposite')&both&won),'recovery')
    dump(dict(all_direction_rows=len(data),unique_price_windows=len(tbl),exclusions=len(different),
              summary_checks=len(summary),counts={k:int(n) for k,n in tbl.match.value_counts().items()}),out/'checks.json')
    print(counts.to_string(index=False))


if __name__=='__main__':
    run(*map(Path,sys.argv[1:]))
