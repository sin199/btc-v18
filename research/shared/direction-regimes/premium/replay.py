"""Verify each published stage before using it. No writes to the checkout or existing outputs."""
import argparse
from hashlib import sha256
import os
from pathlib import Path
import subprocess
import sys
from .files import HERE,PARENT,check


def content(file):
    h=sha256()
    with file.open('rb') as f:
        for b in iter(lambda:f.read(1024*1024),b''):
            h.update(b)
    return h.hexdigest()


def inventory():
    checked={}
    for proof in sorted(HERE.glob('*.sha256')):
        for line in proof.read_text().splitlines():
            code,file=line.split()
            p=(HERE/file).resolve()
            check(p.is_relative_to(HERE) and file not in checked,'manifest collision')
            check(content(p)==code,'modified '+file)
            checked[file]=code
    print('Checked SHA-256 records',len(checked),flush=True)
    return checked


def build(source,binary):
    subprocess.run(['g++','-O3','-Wall','-Wextra','-Werror','-std=c++17',source,'-o',binary],
                   check=True,cwd=PARENT)


def verify(mode,out,cache=None):
    out=out.resolve()
    tree=PARENT.parents[2]
    check(not out.is_relative_to(tree) and not out.exists(),'choose a new folder outside the checkout')
    out.mkdir(parents=True)
    observed=inventory()
    compared=[]
    def call(name,*args):
        print('Running',name,flush=True)
        subprocess.run([sys.executable,'-m','premium.'+name,*args],cwd=PARENT,check=True,
                       env={**os.environ,'OPENBLAS_NUM_THREADS':'1','OMP_NUM_THREADS':'1',
                            'MKL_NUM_THREADS':'1','PYTHONDONTWRITEBYTECODE':'1'})
    def equal(file,rel):
        before=HERE/rel
        if file.is_dir():
            left={x.relative_to(file) for x in file.rglob('*') if x.is_file()}
            right={x.relative_to(before) for x in before.rglob('*') if x.is_file()}
            check(left==right,('directory differs',rel,left^right))
            for f in sorted(left):
                equal(file/f,Path(rel)/f)
        else:
            check(content(file)==observed[str(rel)],'content differs from published '+str(rel))
            compared.append(str(rel))
    def rerun(module,rel,*args):
        target=out/rel
        target.parent.mkdir(parents=True,exist_ok=True)
        call(module,*args,target)
        equal(target,rel)

    if mode in ['bars','raw','all']:
        check(cache is not None,'--cache is required when using public sources')
        path=cache.resolve()
        check(not path.is_relative_to(tree),'keep external markets outside the checkout')
        path.mkdir(parents=True,exist_ok=True)
        exe=out/'decoder'
        build(PARENT/'spot/prints/decode.cpp',exe)
        feed=path/'market'
        tape=path/'tape'
        call('files','download',feed)
    if mode in ['bars','all']:
        rerun('features','inputs',feed)
        rerun('audit_clock','review/clock.json',feed)
        rerun('audit.minutes','audit/minutes',feed)
        call('collect_h',exe,path/'hcache')
        rerun('pace.recheck','pace/parent-check.json',feed,path/'hcache')
    if mode in ['quick','all','bars']:
        rerun('clock','locked')
        rerun('pace.select','pace/merged.csv')
    if mode in ['raw','all']:
        rerun('calendar','days.csv',path/'dayhash')
        rerun('tape','tape.csv',exe,tape)
        rerun('evidence','market',feed,tape)
        rerun('audit.paths','review/paths.json',feed,tape)
        splitter=out/'order'
        build(HERE/'gaps/order.cpp',splitter)
        call('gaps.partition',splitter,exe,path/'parts')
        rerun('gaps.check','gaps/results',feed,tape,path/'parts')
        rerun('gaps.registry','gaps/registry',feed,path/'aggs',path/'parts')
        rerun('first.check','first/audit',feed)
    if mode in ['quick','all']:
        rerun('grade','results')
        rerun('pace.grade','pace/results')
        rerun('compare','changes')
        rerun('first.measure','first/results')
        rerun('pace.floor.count','pace/floor/results')
        rerun('audit.grades','review/grades.json')
        rerun('audit.reconcile','review/reconcile')
    if mode in ['export','all']:
        rerun('review.book','review/BTC-RG14.xlsx')
        rerun('review.plot','review/RG14.png')
        rerun('review.check_book','review/book-check.json',out/'review/BTC-RG14.xlsx')
    check(len(compared)>0,'nothing compared')
    (out/'compared.txt').write_text(''.join(observed[name]+'  '+name+'\n' for name in compared))
    print('IDENTICAL',mode,len(compared),'file(s)',flush=True)


if __name__=='__main__':
    arg=argparse.ArgumentParser(description=__doc__)
    arg.add_argument('mode',choices=['quick','bars','raw','export','all'])
    arg.add_argument('output',type=Path)
    arg.add_argument('--cache',type=Path)
    a=arg.parse_args()
    verify(a.mode,a.output,a.cache)
