"""One command for the frozen core replay and its subsequent price-quality stress test."""
from argparse import ArgumentParser
from pathlib import Path

from premium.files import check
from . import reproduce
from .quality import measure
from .quality.check import audit


def run(out,cache=None,exports=False):
    reproduce.run(out,cache,exports)
    log=(out/'compared.txt').read_text().splitlines()
    (out/'quality').mkdir()
    for name,fn in [('quality/results',measure.run),('quality/check.json',audit)]:
        fn(out/name)
        log.extend(reproduce.match(out,name))
    check(len(log)==len(set(line.split()[1] for line in log))==20+6*(cache is not None)+3*exports,
          'complete distinct artifacts')
    with (out/'all.sha256').open('x') as f:
        for row in sorted(log,key=lambda s:s.split()[1]):
            f.write(row+'\n')
    print('VERIFIED',len(log),'distinct files including price sensitivity')


if __name__=='__main__':
    parser=ArgumentParser(description=__doc__)
    parser.add_argument('output',type=Path)
    parser.add_argument('--cache',type=Path)
    parser.add_argument('--exports',action='store_true')
    args=parser.parse_args()
    run(args.output,args.cache,args.exports)
