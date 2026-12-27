"""Audit the treatment of questionable dates without assuming the day-level flag proves a bad quote."""
from collections import Counter
from pathlib import Path
import sys
import pandas as pd

from premium.files import check,dump,require_files
from ..train import OLD,ROOT,verify
from ..bounds.check import allocate
from ..delay.check import labels,rows

PREM=OLD/'premium'
DAY=86400000


def flags():
    # Independently map every minute in either original price window to UTC days.
    day={int(pd.Timestamp(r.date,tz='UTC').timestamp())//86400:r.trades!=r.official
         for r in pd.read_csv(PREM/'gaps/whole/days.csv').itertuples()}
    p=set(pd.read_csv(PREM/'market/mismatches.csv')['at'])
    h=pd.read_csv(PREM/'gaps/whole/H.csv').set_index('t')
    old=pd.read_csv(PREM/'gaps/whole/exposed.csv')
    primary=set(old.loc[old.model.isin(['H','P']),'t'])
    controls=pd.read_csv(ROOT/'results/ledger.csv.gz').query("model in ['O','J'] and lag==180")
    signs=controls.pivot(index='t',columns='model',values='direction')
    profile=pd.read_csv(ROOT/'quality/results/exposure.csv.gz')
    check(profile.t.is_unique and set(profile.t)==set(signs.index),'all clocks')
    expected=set()
    for r in profile.itertuples():
        stamps=[r.t+60000*i for i in range(37)]
        affected=any(day[t//DAY] for t in stamps)
        if r.panel=='P':
            partial=any(t in p for t in stamps)
        else:
            g=h.loc[r.t]
            partial=g.wrong!=0 or g.last_first==0 or g.last_first!=g.official_open
        check((affected,partial)==(r.calendar,r.minute),'day or minute flags')
        check(r.flag==(affected or partial or r.missing),'mask')
        if r.window=='primary' and r.flag:
            expected.add(r.t)
    check(expected==primary,'old primary risk set')
    return signs,profile


def limits(pairs,m,risk):
    cases=Counter()
    for fast,slow in pairs:
        if fast and slow:
            cases['b' if fast==slow else 'c']+=1
        elif fast or slow:
            cases['x' if fast else 'y']+=1
    out=[]
    for extra in (0,risk):
        cap=allocate(cases['b']+extra,cases['x'],cases['y'],cases['c'],m)
        needed=next(k for k in range(m+1) if 10*(cap[m-k]+k)>=7*m)
        out.extend([cap[m],needed])
    return out


def audit(out):
    verify('RESULTS','DELAY_RESULTS','QUALITY_RESULTS')
    require_files('ARRIVAL_GRID','MARKET','WHOLE_RESULTS')
    votes,profile=flags()
    result=ROOT/'quality/results'
    trace=pd.read_csv(result/'differences.csv.gz').set_index(['window','panel','metric','lag']).sort_index()
    table=pd.read_csv(result/'ranges.csv').set_index(['window','panel','metric'])
    stable=pd.read_csv(ROOT/'delay/results/stability.csv').query("model=='J'").set_index(['window','panel','metric'])
    raw=pd.read_csv(ROOT/'delay/results/seconds.csv.gz').set_index(['window','panel','metric','lag']).sort_index()
    suspect=profile.loc[profile.flag,'t'].to_list()
    market={t:{} for t in votes.index}
    outages=set()
    for r in rows(PREM/'arrival/grid.csv.gz'):
        t=int(r['t'])
        if t in market:
            market[t][int(r['lag'])]=labels(r)
            if min(int(r['entry']),int(r['end']))<=0:
                outages.add(t)
    check(outages==set(profile.loc[profile.missing,'t']),'all missing')
    hours=list(range(180,361))
    tested=0
    caps=0
    for (w,p),g in profile.groupby(['window','panel']):
        flagged=set(g.loc[g.flag,'t'])
        clear=set(g.t)-flagged
        count=len(flagged)
        disagree=sum(votes.at[t,'O']!=votes.at[t,'J'] for t in flagged)
        for i,key in enumerate(['end','first']):
            codes=w,p,key
            tot=table.loc[codes]
            safe=sum(len(set(market[t][m][i] for m in hours))==1 and market[t][180][i]!=0 for t in clear)
            check((safe,safe+count,stable.loc[codes].oracle)==
                  (tot.oracle_lo,tot.oracle_hi,tot.oracle),'full delay quality range')
            m={'primary':600,'recent':120,'early':480}[w]
            choices=[(market[t][180][i],market[t][360][i]) for t in clear]
            check([tot.pess_cap,tot.pess_new,tot.opt_cap,tot.opt_new]==limits(choices,m,count),'joint capacity')
            check((tot.retain,tot.need,tot.n,tot.flagged,tot.opposite_flagged)==
                  (m,m*7//10,len(g),count,disagree),'summary')
            caps+=1
            wins=losses=0
            for lag in hours:
                u=(*codes,lag)
                old,new=raw.loc[u,['O','J']]
                old_adj=old-sum(votes.at[t,'O']==market[t][lag][i] for t in flagged)
                new_adj=new-sum(votes.at[t,'J']==market[t][lag][i] for t in flagged)
                lo=new_adj-old_adj-disagree
                hi=new_adj-old_adj+disagree
                row=trace.loc[u]
                check((row.old,row.old_lo,row.old_hi,row.trial,row.trial_lo,row.trial_hi,
                       row['diff'],row.diff_lo,row.diff_hi,row.n,row.flagged,row.opposite_flagged)==
                      (old,old_adj,old_adj+count,new,new_adj,new_adj+count,
                       new-old,lo,hi,len(g),count,disagree),'paired margins')
                wins+=int(lo>0)
                losses+=int(hi<0)
                tested+=1
            check((wins,losses,len(hours)-wins-losses)==
                  (tot.certain_gain,tot.certain_loss,tot.uncertain),'latency totals')
    check(len(trace)==tested==1810 and len(table)==caps==10,'coverage')
    info=dict(anchors=len(votes),flagged=len(suspect),missing=len(outages),bounds=caps,delays=tested)
    dump(info,out)
    print(info)


if __name__=='__main__':
    audit(Path(sys.argv[1]))
