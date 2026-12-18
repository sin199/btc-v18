"""Execute the unselected breakout rule on existing research archive; NEVER OOS."""
import argparse
from core import *
import data,registry,runner,evaluate,leaderboard
def main():
    a=argparse.ArgumentParser();a.add_argument('dataset',type=Path);a.add_argument('workspace',type=Path);x=a.parse_args()
    m=data.load(x.dataset)[0];s=dict(experiment_id='archive-breakout-v1',participant='example',model_id='breakout-v1',mode='historical',
        start=1765843200000+275*DAY,end=ARCHIVE_END,venues=list(VENUES),lookback=25,cooldown=6,command=['python','model.py'],
        hypothesis='fixed 12-bar range breakout with 2x past24 median volume; illustrative diagnostic, no threshold sweep',
        training_last_label_ms=None,training_sources=['no fit: deterministic fixed rule; previous archive already known'],dataset_id=m['dataset_id'],valid_until=None)
    root=registry.register(x.workspace,s,Path(__file__).with_name('models')/'breakout');d=root/'decisions.jsonl'
    runner.replay(root,x.dataset,d);r=evaluate.evaluate(root,x.dataset,d,root/'result.json')
    print({k:r['venues'][k]['metrics'] for k in VENUES});print(leaderboard.eligible(r))
if __name__=='__main__':main()
