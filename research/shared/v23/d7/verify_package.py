"""Run offline from the extracted V23-D7 archive with Python 3 and NumPy.
Verify the downloaded archive digest first. The inner list only detects changes.
"""
from pathlib import Path
import hashlib
import json
import re
import sys

sys.dont_write_bytecode=True


def verify_manifest(root):
    entries=set()
    for line in (root/'SHA256SUMS').read_text(encoding='utf8').splitlines():
        h,name=line.split('  ',1)
        if (not re.fullmatch('[a-f0-9]{64}',h) or not re.fullmatch('[a-zA-Z0-9_./-]+',name) or
            name in entries or name.startswith('/') or '.' in Path(name).parts or '..' in Path(name).parts):
            raise ValueError('invalid manifest')
        path=root/name
        if not path.resolve().is_relative_to(root.resolve()) or path.is_symlink():
            raise ValueError('unsafe path')
        if hashlib.sha256(path.read_bytes()).hexdigest()!=h:
            raise ValueError('changed file '+name)
        entries.add(name)
    actual={p.relative_to(root).as_posix() for p in root.rglob('*') if p.is_file()
            and p!=root/'SHA256SUMS' and '__pycache__' not in p.parts and p.name!='.DS_Store'}
    if actual!=entries:
        raise ValueError('incomplete manifest')
    return len(entries)


def main():
    root=Path(__file__).resolve().parent
    count=verify_manifest(root)
    import attest
    import audit_diagnostics
    import evidence_rows
    import independent
    ledger=root/'ledger'
    result=root/'score'
    diag=root/'diagnostics'
    doc=json.loads((result/'report.json').read_bytes())
    asof=doc['summary']['asOf']
    tables,states=evidence_rows.tables(ledger,asof)
    for key,body in tables.items():
        if (root/key).read_bytes()!=body:
            raise ValueError('changed index '+key)
    evidence_rows.check_initial(root)
    externally_timed=None
    if doc['summary']['final']:
        public=json.loads((root/'timestamps.json').read_bytes())
        audited=attest.tally(tables['issues.tsv'],(root/'commitments.tsv').read_bytes(),
                              (root/'initial-digests.tsv').read_bytes(),public['events'])
        if audited!=public['verification'] or audited['accepted']!=doc['summary']['issues']:
            raise ValueError('receipt commitments')
        externally_timed=audited['confirmed']
    stats=independent.audit(ledger,result)
    check=audit_diagnostics.audit(ledger,result,diag)
    if states.get('verified',0)!=stats['distinct_pairs'] or 18*stats['verified']!=sum(states.values()):
        raise ValueError('trade count')
    print(json.dumps(dict(files=count,externally_timed=externally_timed,final=doc['summary']['final'],states=states,**stats,**check)))


if __name__=='__main__':
    main()
