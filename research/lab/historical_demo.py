"""Run original R15/Neutral/Price and example model on exactly the historical 90-day archive.
All outcomes labelled historical only; no research tuning, no deployment."""
import argparse,sys
from pathlib import Path
from core import *
import data,baseline,registry,runner,evaluate,leaderboard
HERE=Path(__file__).resolve().parent;ROOT=HERE.parents[1]
def main():
    p=argparse.ArgumentParser();p.add_argument('dataset',type=Path);p.add_argument('workspace',type=Path);a=p.parse_args()
    m=data.load(a.dataset)[0];w=a.workspace;w.mkdir(parents=True,exist_ok=False);results=[]
    for method in ('R15','Neutral','Price','momentum'):
        package=w/'packages'/method
        if method=='momentum':package=HERE/'models/momentum'
        else:baseline.archive_package(ROOT/'research',package,method)
        s=dict(experiment_id='archive-'+method,participant='baseline' if method!='momentum' else 'example',model_id=method,mode='historical',
            start=1765843200000+275*DAY,end=ARCHIVE_END,venues=list(VENUES),lookback=13 if method=='momentum' else 1,cooldown=6 if method=='momentum' else 0,
            command=['python','model.py'],hypothesis='historical regression, not independent evidence',training_last_label_ms=None,training_sources=['original reference archives, repeated history'] if method!='momentum' else ['illustrative fixed rule'],dataset_id=m['dataset_id'],valid_until=None)
        root=registry.register(w,s,package);d=root/'decisions.jsonl';r=root/'result.json'
        runner.replay(root,a.dataset,d);x=evaluate.evaluate(root,a.dataset,d,r);results.append(x)
        print(method,{k:{n:v['metrics'][n] for n in ('alerts','events','hits','f1','net_bp')} for k,v in x['venues'].items()},flush=True)
    board=leaderboard.board(results);put(w/'board.json',board)
    # Explicitly assert the source report's reference counts and rounded mean net.
    expected={'R15':{'bn':(553,256,54,-13.39),'okx':(571,259,55,-11.23)},'Neutral':{'bn':(557,256,64,-10.61),'okx':(590,259,63,-11.75)}}
    for result in results:
        for k,want in expected.get(result['spec']['model_id'],{}).items():
            v=result['venues'][k]['metrics'];got=(v['alerts'],v['events'],v['hits'],round(v['net_bp'],2));need(got==want,f'original report mismatch: {got} != {want}')
    print('PASS: original four-version report exact counts & 2-decimal net parity')
if __name__=='__main__':main()
