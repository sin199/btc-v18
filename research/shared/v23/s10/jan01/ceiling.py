"""Ex post price-only upper bound. No selector, no input to forecast."""
from pathlib import Path
import sys
import numpy as np
import pandas as pd
HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent))
from evaluate import net


def run(dst):
    data=pd.read_csv(HERE/'results/ledger.csv')
    rows=[]
    for key,x in data[data.w.ne(0)&data.actual.notna()].groupby(['venue','h','delay']):
        best=np.maximum(net(x,np.ones(len(x)),14),net(x,-np.ones(len(x)),14))
        assert (best+1e-8>=x.C_net14).all() and (best+1e-8>=x.w_net14).all()
        rows.append(dict(zip(['venue','h','delay'],key),n=len(x),
                         gross_abs_bp=np.mean(abs(x.exit_px/x.entry-1)*10000),
                         best_mean14=best.mean(),best_positive=(best>0).sum(),
                         old_positive=x.w_net14.gt(0).sum(),new_positive=x.C_net14.gt(0).sum()))
    pd.DataFrame(rows).to_csv(dst,index=False,float_format='%.8f')


if __name__=='__main__':
    run(sys.argv[1])
