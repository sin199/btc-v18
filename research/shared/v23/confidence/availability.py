"""Register incomplete annual windows, then replay complete folds only."""
import argparse
from pathlib import Path
from transfer_inputs import BOUNDARY, YEAR, checked, validate_inventory, inventory_page
from transfer import (pd, np, DAY, D, H, STEP, FOLD_LIST, fixed_choices, data_for, run_block,
                      check_fold, older, save, digest, HERE, METHOD, evaluate, validate)
from capture import read

PLANNED = YEAR-len(FOLD_LIST)*H


def windows(raw):
    if len(raw)!=3*YEAR or raw.t.iat[-1]!=BOUNDARY:
        raise ValueError('wrong dates')
    first=older().iloc[:YEAR]
    if first.t.iat[0]!=BOUNDARY+STEP:
        raise ValueError('nonadjacent year')
    combined=pd.concat([raw,first],ignore_index=True)
    validate_inventory(combined)
    for i,name in enumerate(('2022','2023','2024')):
        yield name,combined.iloc[i*YEAR:(i+2)*YEAR].reset_index(drop=True)


def schedule(b):
    """Determine availability on the original time grid before a single model fit."""
    if len(b)!=2*YEAR:
        raise ValueError('wrong training or test span')
    validate_inventory(b)
    folds=[]
    for j,(start,stop) in enumerate(FOLD_LIST):
        missed_train=int(b.volume.iloc[start-YEAR:start].eq(0).sum())
        missed_test=int(b.volume.iloc[start:stop].eq(0).sum())
        folds.append(dict(fold=j+1,train_start=int(b.t.iat[start-YEAR]),train_end=int(b.t.iat[start-1]),
            start=int(b.t.iat[start]),last_signal=int(b.t.iat[stop-H-1]),end=int(b.t.iat[stop-1]),
            train_zero=missed_train,test_zero=missed_test,planned=stop-start-H,
            eligible=not (missed_train or missed_test)))
    return folds


def confirm_page(raw):
    src=HERE/'inputs/zero-page.json.gz'
    if digest(src)!='d280179ecf07a05261f9edc69e3254cd63fc47f2c31e173d2bfc297cf7fd5963':
        raise ValueError('diagnostic changed')
    r=read(src)
    rows=inventory_page(r['rows'],r['end'],300)
    sub=raw[(raw.t>r['end']-300*STEP)&(raw.t<=r['end'])]
    if not np.array_equal(sub.to_numpy(),rows):
        raise ValueError('diagnostic does not match history')
    if sub.volume.eq(0).sum()!=7:
        raise ValueError('unexpected zero count')


def inventory(raw):
    confirm_page(raw)
    ret={'windows':{},'zero_closes':raw.loc[raw.volume==0,'t'].to_list()}
    for name,b in windows(raw):
        folds=schedule(b)
        eligible=[f for f in folds if f['eligible']]
        ret['windows'][name]=dict(folds=folds,count=len(eligible),complete=len(eligible)==len(folds),
                     scheduled=PLANNED,available=sum(f['planned'] for f in eligible))
    return ret


def replay(name,b,directory,folds):
    rows=schedule(b)
    keep=[f for f,status in zip(FOLD_LIST,rows) if status['eligible']]
    dest=directory/name
    if not keep:
        dest.mkdir(exist_ok=False)
        save(dest/'summary.json',dict(period=name,n=0,planned=PLANNED,complete=False,
             folds=0,available_days=0,directions=None,entries=None,comparisons=None))
        return
    parts=[]
    for start,stop in keep:
        offset=start-YEAR
        one=b.iloc[offset:stop].reset_index(drop=True)
        validate(one)
        print(name,'first UTC close',pd.Timestamp(one.t.iat[YEAR],unit='ms'),flush=True)
        part=run_block(one,YEAR,len(one),'okx','transfer',(METHOD,))
        part['idx']+=offset
        check_fold(b,part,start,stop)
        parts.append(part)
    z=pd.concat(parts,ignore_index=True)
    tmp=folds/f'okx-{name}.csv.gz'
    if tmp.exists():
        raise FileExistsError(tmp)
    z.to_csv(tmp,index=False,compression={'method':'gzip','mtime':0})
    evaluate(b,z,name,dest,keep)


def run():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('source',type=Path)
    p.add_argument('folds',type=Path,help='contains the original okx-year.csv.gz')
    p.add_argument('dest',type=Path)
    p.add_argument('--inventory-only',action='store_true')
    a=p.parse_args()
    fixed_choices()
    raw=checked(a.source,inventory=True)
    data=inventory(raw)
    a.dest.mkdir(exist_ok=False,parents=True)
    save(a.dest/'coverage.json',data)
    for name,state in data['windows'].items():
        print(name,state['count'],'folds',state['available'],'of',PLANNED,flush=True)
    if a.inventory_only:
        return
    for name,b in windows(raw):
        replay(name,b,a.dest,a.folds)
    primary,_=data_for('year','okx')
    q=pd.read_csv(a.folds/'okx-year.csv.gz',float_precision='round_trip')
    evaluate(primary,q,'primary',a.dest/'primary')


if __name__=='__main__':
    run()
