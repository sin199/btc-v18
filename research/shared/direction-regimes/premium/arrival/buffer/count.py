"""Aggregate timing limits for an unaltered roster. No selection of observations."""
from pathlib import Path
import sys
import numpy as np
import pandas as pd
from ...files import check,csv,HERE,require_files


def lengths(correct):
    """Longest streak for each row via the most recent failure."""
    j=np.arange(1,correct.shape[1]+1,dtype=np.int32)
    last=np.maximum.accumulate(np.where(correct,0,j),axis=1)
    return (j-last).max(axis=1)


def limits(correct):
    n,w=correct.shape
    check(correct.dtype==bool and n>0 and w>0,'non-empty binary matrix')
    longest=lengths(correct)
    count=np.bincount(longest,minlength=w+1)[1:][::-1].cumsum()[::-1]
    goal=(n*7+9)//10
    common=int(correct.sum(axis=0).max())
    check(count[0]>=common>=count[-1],'nesting')
    return goal,common,int((count>=goal).sum()),count


def run(out):
    require_files('BUFFER_SCOPE','ARRIVAL_GRID','ARRIVAL_RESULTS','FIRST_RESULTS')
    out.mkdir()
    grid=pd.read_csv(HERE/'arrival/grid.csv.gz')
    states=pd.read_csv(HERE/'first/results/states.csv.gz')
    reference=pd.read_csv(HERE/'arrival/results/summary.csv').set_index(['window','model','side'])
    anchors=grid.t.unique()
    check(np.all(np.diff(anchors)>0) and np.array_equal(np.repeat(anchors,181),grid.t) and
          np.array_equal(np.tile(np.arange(180,361),len(anchors)),grid.lag),'complete grid')
    def view(col):
        return grid[col].to_numpy().reshape(len(anchors),181)
    a,b=view('entry'),view('end')
    market=dict(first=np.where((a>0)&(view('hit_sec')>=0),view('side'),0),
                end=np.where((a>0)&(b>0),np.sign(b-a),0))
    use=states[states.model.isin(['P','F','R','H','K_R','K_P'])&states.lag.eq(180)]
    rows=[]
    allwidth=[]
    for (window,model),x in use.groupby(['window','model']):
        check(x.t.is_unique and x.direction.abs().eq(1).all(),'direction')
        for side,d in [('all',0),('long',1),('short',-1)]:
            sub=x if d==0 else x[x.direction==d]
            idx=np.searchsorted(anchors,sub.t)
            check(np.array_equal(anchors[idx],sub.t),'missing path')
            ref=reference.loc[(window,model,side)]
            y=sub.direction.to_numpy()[:,None]
            tests={k:v[idx]==y for k,v in market.items()}
            tests['joint']=tests['first']&tests['end']
            for name,hits in tests.items():
                goal,best,span,tally=limits(hits)
                expected={'first':ref.always_first,'end':ref.always_end,'joint':ref.stable_both}
                check(tally[-1]==expected[name] and len(sub)==ref.n,'every-second check')
                if name!='joint':
                    check(tally[0]==(ref.ever_first if name=='first' else len(sub)-ref.never_correct),
                          'any-second check')
                key=dict(window=window,model=model,side=side,test=name,n=len(sub),need70=goal)
                rows.append(dict(**key,constant_max=best,width70=span,any_second=tally[0],
                                 plus_minus_15=tally[30],all_seconds=tally[-1],
                                 short_any=max(0,goal-tally[0]),short_pm15=max(0,goal-tally[30]),
                                 short_all=max(0,goal-tally[-1])))
                allwidth.extend(dict(**key,width=j+1,upper=v) for j,v in enumerate(tally))
    s=pd.DataFrame(rows)
    csv(s,out/'bounds.csv')
    csv(pd.DataFrame(allwidth),out/'widths.csv.gz')
    print(s.query("window=='primary' and side=='all'").to_string(index=False))


if __name__=='__main__':
    run(Path(sys.argv[1]))
