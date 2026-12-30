"""Rebuild T and T+5 with the same past-only RF01 fit. No outcomes here."""
from pathlib import Path
import sys
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from market import CUTS, START, M, dump, minutes, require, np, pd
from upstream import learn, label, five


def revised(old, g2):
    return np.where(g2 == -old, g2, old)


def build(bars, valid, saved, folds):
    blocks = []
    for k,z in saved.groupby('block', sort=True):
        print('refit',k,flush=True)
        row = folds.loc[k]
        lo,hi = int(row.train_first), int(row.train_end)
        require(hi == CUTS[k]-60*M, 'embargo')
        ix = (bars.t>=lo) & (bars.t<=hi)
        model, info = learn(bars[ix].reset_index(drop=True),valid[ix],CUTS[k])
        require(abs(info['p90']-row.p90)<1e-10, 'different historical fit')
        span = (bars.t>=CUTS[k]-288*5*M) & (bars.t<=z.t.max()+5*M)
        tape = bars[span].reset_index(drop=True)
        flags = valid[span]
        u = label(tape,flags,model).set_index('t')
        old = u.loc[z.t]
        for name in ['side','d1','fade']:
            np.testing.assert_array_equal(z[name],old[name])
        np.testing.assert_allclose(z.score,old.score,rtol=0,atol=1e-9)
        # Replay a prefix to guard against accidental future access.
        midpoint = z.t.iat[len(z)//2]+5*M
        n = int((tape.t<=midpoint).sum())
        prefix = label(tape.iloc[:n], flags[:n],model).set_index('t')
        pd.testing.assert_frame_equal(u.loc[:midpoint], prefix, check_exact=False,
                                      atol=1e-10,rtol=0)
        new = u.reindex(z.t+5*M)
        side = z.side.to_numpy()
        g5 = new.side.fillna(0).to_numpy(int)
        def fallback(v):
            v = v.fillna(0).to_numpy()
            return np.where(v==0,side,np.sign(v)).astype(int)
        blocks.append(pd.DataFrame(dict(t=z.t.to_numpy(), block=k, side=side,
            g5=g5, valid=new.side.notna().astype(int).to_numpy(),
            R=revised(side,g5), D=fallback(new.d1), C=fallback(new.score),
            H=fallback(new.fade), K=np.where(g5==side,side,0))))
    return pd.concat(blocks,ignore_index=True)


def run(folder,out):
    fixed = HERE.parent/'results'
    q = pd.read_csv(fixed/'decisions.csv',float_precision='round_trip')
    folds = pd.read_csv(fixed/'folds.csv',float_precision='round_trip').set_index('block')
    bars,valid = five(minutes(folder,'perp'))
    calls = build(bars,valid,q,folds)
    require(len(calls)==4042 and calls.t.equals(q.t), 'calendar')
    out.mkdir(exist_ok=False)
    dump(calls,out,'calls')


if __name__=='__main__':
    run(*map(Path,sys.argv[1:]))
