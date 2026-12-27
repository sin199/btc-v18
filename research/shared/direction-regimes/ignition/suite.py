"""Regenerate each layer outside the checkout and verify it against the public snapshot."""
from argparse import ArgumentParser
from hashlib import sha256
from pathlib import Path

from premium.files import check
from first_move import train as parent
from . import gate,score,check_counts
from .ranking import compare,check as check_rank
from .recovery import stream,check as check_recovery


def pool(path):
    if path.is_file():
        return [path]
    return sorted(q for q in path.rglob('*') if q.is_file())


def equal(work,rel):
    current=work/rel
    expected=gate.ROOT/rel
    check(current.exists() and expected.exists(),'missing output '+rel)
    a=[p.relative_to(work) for p in pool(current)]
    b=[p.relative_to(gate.ROOT) for p in pool(expected)]
    check(len(a)>0 and a==b,'output paths '+rel)
    result={}
    for p in a:
        content=(work/p).read_bytes()
        check(content==(gate.ROOT/p).read_bytes(),'output bytes '+str(p))
        result[str(p)]=sha256(content).hexdigest()
    return result


def run(work,cache=None,exports=False):
    work=work.resolve()
    check(not work.exists() and not work.is_relative_to(gate.ROOT.parent),'use a new external directory')
    gate.verify(*[p.stem for p in gate.ROOT.glob('*.sha256')])
    parent.verify(*[p.stem for p in parent.ROOT.glob('*.sha256')])
    if cache is not None:
        cache=cache.resolve()
        check(all((cache/p).is_dir() for p in ['market','tape','hcache']),'complete RG14 cache required')
    work.mkdir()
    checked={}
    def stage(rel,fn,*inputs):
        print('Verifying',rel,flush=True)
        path=work/rel
        path.parent.mkdir(exist_ok=True,parents=True)
        fn(*inputs,path)
        checked.update(equal(work,rel))
    if cache is not None:
        from . import check_gate,check_market
        stage('locked',gate.build,cache/'market')
        stage('check_gate.json',check_gate.audit,cache/'market')
    stage('results',score.run)
    if cache is not None:
        stage('market_check.json',check_market.audit,cache)
    stage('count_check.json',check_counts.run)
    stage('ranking/results',compare.run)
    stage('ranking/check.json',check_rank.audit)
    stage('recovery/results',stream.run)
    stage('recovery/check.json',check_recovery.run)
    if exports:
        from .review import book,plot,check as readback
        stage('review/RG16.png',plot.create)
        stage('review/BTC-RG16.xlsx',book.create)
        stage('review/check.json',readback.audit,work/'review/BTC-RG16.xlsx')
    check(len(checked)==15+6*(cache is not None)+3*exports,'unique outputs')
    with (work/'verified.sha256').open('x') as out:
        for k in sorted(checked):
            out.write(checked[k]+'  '+k+'\n')
    print('VERIFIED',len(checked),'unique files')


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    p.add_argument('work',type=Path)
    p.add_argument('--cache',type=Path)
    p.add_argument('--exports',action='store_true')
    args=p.parse_args()
    run(args.work,args.cache,args.exports)
