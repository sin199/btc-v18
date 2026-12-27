"""Recheck all exported research data, including the separate delay-width audit.

Supply a new output directory, freshly fetched premium digests and the completed
suite output directories. No git, network, account access or writes inside the tree.
"""
from collections import Counter
from hashlib import sha256
from pathlib import Path
import sys
from ..files import PARENT,HERE,check,dump
from ..replay import inventory,content

PROOF='review/reproduction.json'


def evidence(root,manifest,files):
    root=root.resolve()
    observed={}
    for name,digest in files:
        check(name not in observed and manifest.get(name)==digest,'unexpected or duplicate file '+name)
        path=(root/name).resolve()
        check(path.is_relative_to(root) and path.is_file(),'missing or external replay artifact')
        check(content(path)==digest,'published digest mismatch for '+name)
        observed[name]=digest
    check(len(observed)>0,'no replay evidence')
    return observed


def proof(out,source,runs):
    from ..arrival.buffer import count as buffered,check as independent
    out=out.resolve()
    check(not out.is_relative_to(PARENT.parents[2]) and not out.exists(),'use a new external folder')
    out.mkdir()
    scope=inventory()
    expected={k:v for k,v in scope.items() if Path(k).suffix in ['.csv','.gz','.json','.png','.xlsx']
              and k!=PROOF}
    present={str(f.relative_to(HERE)) for f in HERE.rglob('*')
             if f.is_file() and f.suffix not in ('.pyc','.sha256') and '__pycache__' not in f.parts}
    check(set(scope)==present,'unlisted research files')
    claimed=Counter()
    for run in runs:
        check(not run.resolve().is_relative_to(PARENT.parents[2]),'use external outputs')
        rows=[]
        for line in (run/'compared.txt').read_text().splitlines():
            digest,name=line.split()
            rows.append((name,digest))
        group=evidence(run,expected,rows)
        claimed.update(group.keys())
    check(not source.resolve().is_relative_to(PARENT.parents[2]),'external premium digests required')
    check(content(source)==expected['premium.csv'],'premium digest list differs')
    claimed.update(['premium.csv'])
    folder=out/'arrival/buffer'
    folder.mkdir(parents=True)
    buffered.run(folder/'results')
    independent.audit(folder/'check.json')
    targets=[(str(f.relative_to(out)),content(f)) for f in folder.rglob('*') if f.is_file()]
    check(len(targets)==3,'buffer outputs')
    claimed.update(evidence(out,expected,targets).keys())
    check(set(claimed)==set(expected),('unverified data files',sorted(set(expected)^set(claimed))))
    index=''.join(expected[k]+'  '+k+'\n' for k in sorted(claimed))
    (out/'compared.txt').write_text(index)
    stats=dict(unique_data_files=len(claimed),index_sha256=sha256(index.encode()).hexdigest(),
               groups={k:sum(Path(p).suffix==k for p in claimed)
                       for k in sorted({Path(p).suffix for p in claimed})})
    dump(stats,out/'reproduction.json')
    if PROOF in scope:
        check(content(out/'reproduction.json')==scope[PROOF],'release digest')
    print(stats)


if __name__=='__main__':
    dest,pins,*folders=map(Path,sys.argv[1:])
    proof(dest,pins,folders)
