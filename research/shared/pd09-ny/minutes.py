"""Public UM ZIP and OKX history-candles. Only the pre-registered ambiguous bars."""
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
import sys
H=Path(__file__).resolve().parent
sys.path.insert(0,str(H.parent/'pd07-touch'))
from fetch import collect,pd


def main(out):
    if out.exists() or not __debug__: raise ValueError('Need fresh output and assertions')
    g=pd.read_csv(H/'../pd08-timing/results/ledger.csv')
    q=g[(g.policy=='NY')&g.state.isin(['both','uncertain'])]
    wanted=sorted(set(zip(q.venue,q.decision_ms+(q.bar-1)*300000)))
    assert len(wanted)==len(q)==74
    with ThreadPoolExecutor(3) as pool:
        data=list(pool.map(collect,wanted))
    out.mkdir()
    logs=pd.DataFrame([r for r,_ in data])
    logs.to_csv(out/'sources.csv',index=False)
    pd.DataFrame([r for _,part in data for r in part],columns=['venue','bar_ms','t','o','h','l','c']).to_csv(out/'bars.csv',index=False)
    print(logs.groupby(['venue','status']).size())


if __name__=='__main__':
    main(Path(sys.argv[1]))
