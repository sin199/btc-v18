"""Derive only missing Neutral gates using the original pre-OOS calibration and frozen bank."""
import os,sys,json,hashlib,subprocess,math,tempfile
from pathlib import Path
HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[1]
HISTORY=ROOT.parent/'btc-history'
def sha(p): return hashlib.sha256(p.read_bytes()).hexdigest()
def main():
    os.chdir(ROOT/'research')
    sys.path.insert(0,str(Path.cwd()))
    from simulate import load,factors,native,makepaths,D,N,np
    with tempfile.TemporaryDirectory() as temp:
        # native() expects calc.so relative to cwd; compile in temp, then restore.
        subprocess.run(['g++','-O3','-std=c++17','-fPIC','-shared','paths.cpp','-o',temp+'/calc.so'],check=True)
        models={}
        for k in ['bn','okx']:
            b=load(k); sigma,p,x,valid=factors(b,k); t=np.arange(N)
            tr=np.flatnonzero(valid&(t>=275*D)&(t+12<335*D))
            cal=np.flatnonzero(valid&(t>=335*D)&(t+12<365*D))
            ids=np.sort(np.random.default_rng(181865).choice(tr,1024,replace=False))
            past,v,bank=makepaths(b,sigma,ids,cal)
            m=json.loads((ROOT/'web'/f'{k}.json').read_text())
            np.testing.assert_array_equal(bank,np.array(m['bank']))
            os.chdir(temp)
            try: counts=native(past,v,bank)
            finally: os.chdir(ROOT/'research')
            neutral=float(np.quantile(counts[:,:2].max(1)/2048,.98))
            for name,X in [('price',p),('full',x)]:
                spec=m[name]; z=np.clip(X[cal]/spec['rms'],-5,5)@spec['w']
                bias=2/(1+np.exp(-z))-1
                cut=float(np.quantile(((counts[:,:2]+bias[:,None]*counts[:,2:])/2048).max(1),.98))
                assert abs(cut-spec['cut'])<1e-12,(k,name,cut,spec['cut'])
            risk=json.loads((HISTORY/'versions/v17/src'/f'v17-{k}.json').read_text())
            models[k]={'neutral_cut':neutral,'price_cut':m['price']['cut'],'full_cut':m['full']['cut'],
                'cal_count':len(cal),'train_last_label_ms':int(b[tr[-1]+12,0]+300000),
                'cal_last_label_ms':int(b[cal[-1]+12,0]+300000),'bank_seed':181865,
                'risk_trained_through_ms':risk['trainedThrough'],'risk_samples':risk['samples'],
                'risk_base_log_odds':risk['riskBase'],'risk_baseline':1/(1+math.exp(-risk['riskBase']))}
    files={}
    for base,paths in [(ROOT,['web/bn.json','web/okx.json','web/engine.mjs','research/paths.cpp','research/score.py','research/common.py','research/train.py','research/simulate.py','research/integrity.py','research/CHECKSUMS','research/binance.bin','research/okx.bin','research/requirements.txt']),
                       (HISTORY,['versions/v17/src/muse-v15.txt','versions/v15/src/muse-v15.txt','versions/v17/src/v17.js','versions/v17/src/v17-bn.json','versions/v17/src/v17-okx.json','versions/v17/study/train.py'])]:
        for p in paths: files[('history/' if base==HISTORY else 'repo/')+p]=sha(base/p)
    result={'status':'DRAFT_NOT_PREREGISTERED','repo_head':'df7f62ba935c6fa8dd13333a87d7966be00d5223','history_head':'24c949d38e00ae6fd6a97fd3a777c15f384f30eb','start_ms':1797638400000,'end_ms':1799971200000,'risk_threshold':.32,'cooldown_bars':6,'bootstrap_seed':181702,'models':models,'sha256':files,'v15_training_cutoff_verified':False}
    (HERE/'freeze.json').write_text(json.dumps(result,indent=2)+'\n')
if __name__=='__main__':main()
