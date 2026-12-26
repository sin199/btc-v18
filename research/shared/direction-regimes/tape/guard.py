"""Mutation checks for the fixed late-receipt experiment. Never re-score the altered data."""
from pathlib import Path
import json
import sys
import numpy as np
import pandas as pd
from tape.source import calls, TEST, TRAIN_STOP
from tape.windows import seconds, prior_close, labels, make_inputs
from tape.predict import compute


def run(folder,raw,lock,target):
    table=calls()
    x=seconds(folder,lock/'archives.csv',table,fit_only=True)
    withheld=(table.t+2_140_000>TRAIN_STOP).values
    assert (x[withheld,90:]==-2).all()
    previous=prior_close(raw,table)
    fixed=pd.read_csv(lock/'inputs.csv')
    train=pd.read_csv(lock/'train.csv')
    decisions=pd.read_csv(lock/'calls.csv')
    weights=json.loads((lock/'weights.json').read_text())
    # Any attempted read of the withheld segment now returns a different value.
    x[withheld,90:]=123456789
    current=make_inputs(table,x[:,:90],previous)
    pd.testing.assert_frame_equal(current,fixed)
    matured=labels(current,x)
    pd.testing.assert_frame_equal(matured.reset_index(drop=True),train)
    output,model=compute(current,matured)
    assert model==weights
    pd.testing.assert_frame_equal(output.reset_index(drop=True),decisions)
    starts=pd.date_range('2024-12-01',periods=24,freq='MS',tz='UTC')
    copies=0
    for stamp in starts:
        cutoff=stamp.value//10**6
        test=current.copy()
        after=test.t>=cutoff
        test.loc[after,'G']*=-1
        temp=test.loc[after,['buy60','buy30','close60']].to_numpy(copy=True)
        test.loc[after,'buy60']=test.loc[after,'sell60']
        test.loc[after,'buy30']=test.loc[after,'sell30']
        test.loc[after,'sell60']=temp[:,0]
        test.loc[after,'sell30']=temp[:,1]
        test.loc[after,'close60']=temp[:,2]*2
        changed,calc=compute(test,matured)
        assert calc==model
        stable=changed.t<cutoff
        pd.testing.assert_frame_equal(changed[stable],output[stable])
        copies+=int(stable.sum())
    report=dict(embargoed_and_test_windows=int(withheld.sum()),hidden_seconds_per_window=x.shape[1]-90,
                training_labels_unchanged=len(train),predictions_unchanged=len(decisions),
                future_input_mutations=len(starts),earlier_decisions_rechecked_with_repetitions=copies)
    with target.open('x') as f:
        json.dump(report,f,sort_keys=True,indent=2)
        f.write('\n')
    print(report)


if __name__=='__main__':
    assert __debug__
    run(*map(Path,sys.argv[1:]))
