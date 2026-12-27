"""Verify pinned inputs, run outside the checkout, compare each product by bytes."""
from argparse import ArgumentParser
from hashlib import sha256
from pathlib import Path
import warnings

import pandas as pd

from premium.files import check
from .train import ROOT,verify
from . import train,grade,verify_counts
from .bounds import count as limits,check as splits
from .delay import scan,check as seconds


def files(path):
    return sorted(p for p in path.rglob('*') if p.is_file()) if path.is_dir() else [path]


def match(work,name):
    baseline=ROOT/name
    result=work/name
    check(baseline.exists() and result.exists() and baseline.is_dir()==result.is_dir(),name)
    expected=[p.relative_to(ROOT) for p in files(baseline)]
    actual=[p.relative_to(work) for p in files(result)]
    check(expected==actual,'unexpected output list '+name)
    output=[]
    for rel in expected:
        content=(work/rel).read_bytes()
        check(content==(ROOT/rel).read_bytes(),'byte mismatch '+str(rel))
        output.append(sha256(content).hexdigest()+'  '+str(rel))
    return output


def run(work,cache=None,exports=False):
    work=work.resolve()
    check(not work.is_relative_to(ROOT.parent) and not work.exists(),'new external directory required')
    verify(*[p.stem for p in sorted(ROOT.glob('*.sha256'))])
    if cache is not None:
        cache=cache.resolve()
        check(all((cache/p).is_dir() for p in ['market','hcache','tape']),'need completed public cache')
    work.mkdir()
    completed=[]

    def run_stage(name,fn,*args):
        path=work/name
        path.parent.mkdir(exist_ok=True,parents=True)
        print('Processing',name,flush=True)
        fn(*args,path)
        completed.extend(match(work,name))

    if cache is not None:
        from . import verify_fit,verify_market
        run_stage('locked',train.build,cache/'market')
        run_stage('fit_check.json',verify_fit.audit,cache/'market')
    run_stage('results',grade.run)
    if cache is not None:
        run_stage('market_check.json',verify_market.audit,cache)
    run_stage('count_check.json',verify_counts.verify_all)
    run_stage('bounds/results',limits.run)
    with warnings.catch_warnings():
        warnings.filterwarnings('ignore',category=pd.errors.PerformanceWarning,
                                message='indexing past lexsort depth.*')
        run_stage('bounds/check.json',splits.audit)
    run_stage('delay/results',scan.run)
    run_stage('delay/check.json',seconds.audit)
    if exports:
        from .review import plot,book,readback
        run_stage('review/RG15.png',plot.create)
        run_stage('review/BTC-RG15.xlsx',book.create)
        run_stage('review/check.json',readback.audit,work/'review/BTC-RG15.xlsx')
    check(len(completed)==16+6*(cache is not None)+3*exports,'output count')
    (work/'compared.txt').write_text(''.join(r+'\n' for r in sorted(completed)))
    print('VERIFIED',len(completed),'files',flush=True)


if __name__=='__main__':
    a=ArgumentParser(description=__doc__)
    a.add_argument('output',type=Path)
    a.add_argument('--cache',type=Path,help='also rebuild the training data and receipt paths')
    a.add_argument('--exports',action='store_true',help='also reproduce the CJK chart and workbook')
    opt=a.parse_args()
    run(opt.output,opt.cache,opt.exports)
