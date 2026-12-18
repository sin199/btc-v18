"""Shared immutable artifacts and canonical JSON. No account or order functionality."""
import csv,hashlib,json,math,os,re,time
from pathlib import Path
F=300000
DAY=86400000
ARCHIVE_END=1797379200000
VENUES=('bn','okx')
SCHEMA='btc-lab/v1'
def now():return time.time_ns()//1000000
def need(test,msg):
    if not test:raise ValueError(msg)
def canonical(obj):return (json.dumps(obj,sort_keys=True,separators=(',',':'),ensure_ascii=False,allow_nan=False)+'\n').encode()
def digest(data):return hashlib.sha256(data).hexdigest()
def sha(path):return digest(Path(path).read_bytes())
def read(path):return json.loads(Path(path).read_bytes())
def new(path,data):
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
    with path.open('xb') as f:f.write(data)
def put(path,obj):new(path,canonical(obj))
def jsonl(path):
    with Path(path).open() as f:
        return [json.loads(l) for l in f if l.strip()]
def write_rows(path,rows):new(path,b''.join(canonical(r) for r in rows))
def identifier(s):need(isinstance(s,str) and re.fullmatch(r'[a-zA-Z0-9][a-zA-Z0-9_.-]{0,79}',s) and s not in ('.','..'),'invalid identifier');return s
def file_map(root):
    root=Path(root);out={}
    for p in sorted(root.rglob('*')):
        need(not p.is_symlink(),'symlinks prohibited in frozen package')
        if p.is_file() and '__pycache__' not in p.parts:out[p.relative_to(root).as_posix()]=sha(p)
    return out
def verify_files(root,expected):need(file_map(root)==expected,'frozen file hash mismatch')
def day(t):return t//DAY
def finite(x):return type(x) in (int,float) and math.isfinite(x)
def instant(s):
    from datetime import datetime,timezone
    d=datetime.fromisoformat(s.replace('Z','+00:00'));need(d.tzinfo is not None,'timezone required')
    return int(d.timestamp()*1000)
