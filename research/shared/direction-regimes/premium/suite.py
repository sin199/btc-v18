"""One command for accounting plus the additional timing, coverage and solver-independent audits."""
import argparse
import os
from pathlib import Path
import subprocess
import sys
from .files import PARENT, HERE, check
from .replay import content,verify


def run(mode,out,cache):
    os.environ.update(OPENBLAS_NUM_THREADS='1',OMP_NUM_THREADS='1',MKL_NUM_THREADS='1',
                      PYTHONDONTWRITEBYTECODE='1')
    out=out.resolve()
    cache=cache.resolve() if cache else None
    verify(mode,out,cache)
    with (out/'compared.txt').open('a') as log:
        def extra(module,relative,*argv):
            dest=out/relative
            dest.parent.mkdir(parents=True,exist_ok=True)
            subprocess.run([sys.executable,'-m','premium.'+module,*argv,dest],check=True,cwd=PARENT)
            expected=HERE/relative
            files=sorted(dest.rglob('*')) if dest.is_dir() else [dest]
            if dest.is_dir():
                check([p.relative_to(dest) for p in files]==[p.relative_to(expected) for p in sorted(expected.rglob('*'))],
                      'extra file list')
            for file in files:
                if not file.is_file():
                    continue
                name=file.relative_to(out)
                digest=content(file)
                check(digest==content(HERE/name),'audit differs '+str(name))
                log.write(digest+'  '+str(name)+'\n')
        if mode in ('raw','all'):
            extra('gaps.whole','gaps/whole',cache/'market',cache/'hcache')
            extra('arrival.grid','arrival/grid.csv.gz',cache/'tape',cache/'hcache')
        if mode in ('quick','all'):
            extra('pace.floor.verify','pace/floor/check.json')
            extra('arrival.score','arrival/results')
        if mode in ('raw','all'):
            extra('arrival.verify','arrival/check.json',cache/'tape',cache/'hcache')
    result=(out/'compared.txt').read_text().splitlines()
    check(len(set(result))==len(result),'duplicate artifact check')
    print('VERIFIED',mode,len(result),'file(s), including supplemental checks')


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mode',choices=['quick','bars','raw','export','all'])
    parser.add_argument('output',type=Path)
    parser.add_argument('--cache',type=Path)
    opts=parser.parse_args()
    run(opts.mode,opts.output,opts.cache)
