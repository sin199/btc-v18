"""Public read-only acquisition; immutable first observed bars plus raw evidence."""
import hashlib,json,sqlite3,time,urllib.request,urllib.parse,concurrent.futures
from pathlib import Path
import numpy as np
from .features import F
DAY=86400000
ROOT=Path(__file__).resolve().parents[1]
FIELDS=('o','h','l','c','v','q','idx','mark')
def now():return time.time_ns()//1_000_000
def sha(x):return hashlib.sha256(x).hexdigest()
def connect(path):
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
    db=sqlite3.connect(path,timeout=30);db.row_factory=sqlite3.Row
    db.executescript("""
    PRAGMA journal_mode=WAL;
    CREATE TABLE IF NOT EXISTS raw(hash TEXT PRIMARY KEY,venue TEXT,url TEXT,received INTEGER,body BLOB);
    CREATE TABLE IF NOT EXISTS bars(venue TEXT,open_ms INTEGER,o REAL,h REAL,l REAL,c REAL,v REAL,q REAL,idx REAL,mark REAL,observed INTEGER,source TEXT,evidence TEXT,PRIMARY KEY(venue,open_ms));
    CREATE TABLE IF NOT EXISTS conflicts(venue TEXT,open_ms INTEGER,received INTEGER,evidence TEXT,PRIMARY KEY(venue,open_ms,received,evidence));
    CREATE TABLE IF NOT EXISTS forecasts(venue TEXT,t INTEGER,created INTEGER,body TEXT,hash TEXT,PRIMARY KEY(venue,t));
    CREATE TABLE IF NOT EXISTS models(venue TEXT,begin INTEGER,sha TEXT,body BLOB,training_hash TEXT,PRIMARY KEY(venue,begin));
    CREATE TABLE IF NOT EXISTS failures(venue TEXT,t INTEGER,created INTEGER,reason TEXT);
    """);return db
def valid_row(r):
    a=np.asarray(r,dtype=float)
    if a.shape!=(9,) or not np.isfinite(a).all() or a[0]%F!=0 or (a[1:]<=0).any():return False
    _,o,h,l,c,v,q,idx,mark=a
    return l<=min(o,c)<=max(o,c)<=h and l-.01<=q/v<=h+.01 and abs(c/idx-1)<.05 and abs(c/mark-1)<.05
def insert(db,k,r,obs,source,evidence):
    if k not in ('bn','okx') or not valid_row(r) or r[0]+F>obs:raise ValueError('invalid/unfinished bar')
    t=int(r[0]); old=db.execute('SELECT * FROM bars WHERE venue=? AND open_ms=?',(k,t)).fetchone()
    if old:
        if not np.allclose([old[f] for f in FIELDS],r[1:],rtol=1e-9,atol=1e-9):
            db.execute('INSERT OR IGNORE INTO conflicts VALUES(?,?,?,?)',(k,t,obs,evidence))
        return False
    db.execute('INSERT INTO bars VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)',(k,t,*map(float,r[1:]),obs,source,evidence))
    return True
def seed(db):
    out={}; obs=now()
    for k,name,width in [('bn','binance.bin',10),('okx','okx.bin',9)]:
        p=ROOT/name; raw=p.read_bytes(); digest=sha(raw); b=np.frombuffer(raw,dtype='<f8').reshape(-1,width)
        if k=='bn':b=np.delete(b,7,axis=1)
        if len(b)!=105120 or not np.array_equal(b[:,0],1765843200000+F*np.arange(len(b))):raise ValueError('R15 archive layout')
        expected=dict((line.split('  ',1)[1],line.split('  ',1)[0]) for line in (ROOT/'CHECKSUMS').read_text().splitlines())[name]
        if digest!=expected:raise ValueError('R15 archive hash mismatch')
        n=sum(insert(db,k,r,obs,'r15_archive',digest) for r in b if valid_row(r));out[k]=dict(inserted=n,sha256=digest,rows=len(b))
    db.commit();return out
def load(db,k,end,asof,start=None):
    where='venue=? AND open_ms<? AND observed<=?'; params=[k,end,asof]
    if start is not None:where+=' AND open_ms>=?';params.append(start)
    data=db.execute('SELECT * FROM bars WHERE '+where+' ORDER BY open_ms',params).fetchall()
    if not data:raise ValueError('NO_DATA')
    begin=int(data[0]['open_ms']) if start is None else start
    grid=np.arange(begin,end,F,dtype=np.int64); b=np.full((len(grid),9),np.nan);b[:,0]=grid
    rowmeta={}; bad={x[0] for x in db.execute('SELECT open_ms FROM conflicts WHERE venue=? AND received<=?',(k,asof))}
    for row in data:
        t=row['open_ms'];i=(t-begin)//F
        if t not in bad:
            b[i,1:]=[row[f] for f in FIELDS];rowmeta[t]=dict(observed=row['observed'],source=row['source'],evidence=row['evidence'])
    return b,rowmeta
def request(url,k):
    if not url.startswith(('https://fapi.binance.com/fapi/v1/','https://www.okx.com/api/v5/')):raise ValueError('public allowlist')
    req=urllib.request.Request(url,headers={'User-Agent':'BTC-V18-R16-research/1','Accept':'application/json'})
    with urllib.request.urlopen(req,timeout=12) as res:
        body=res.read()
    obs=now();data=json.loads(body)
    if k=='okx':
        if data.get('code')!='0':raise ValueError('OKX_PUBLIC_RESPONSE')
        data=data['data']
    if not isinstance(data,list):raise ValueError('PUBLIC_RESPONSE')
    return url,obs,body,data
def verify_clock(db,k):
    url='https://fapi.binance.com/fapi/v1/time' if k=='bn' else 'https://www.okx.com/api/v5/public/time'
    a=now()
    with urllib.request.urlopen(url,timeout=6) as res:raw=res.read()
    b=now();z=json.loads(raw)
    ts=int(z['serverTime'] if k=='bn' else z['data'][0]['ts'])
    digest=sha(raw);db.execute('INSERT OR IGNORE INTO raw VALUES(?,?,?,?,?)',(digest,k,url,b,raw));db.commit()
    if b-a>6000 or abs(ts-(a+b)/2)>60000:raise ValueError('EXCHANGE_CLOCK_MISMATCH')
    return digest
def urls(k,start,end,limit,live=False):
    # [start,end) UTC bar opening timestamps; OKX "after" returns older rows.
    if k=='bn':
        base='https://fapi.binance.com/fapi/v1/'
        res=[]
        for p,id_ in [('klines','symbol'),('indexPriceKlines','pair'),('markPriceKlines','symbol')]:
            res.append(base+p+'?'+urllib.parse.urlencode({id_:'BTCUSDT','interval':'5m','startTime':start,'endTime':end-1,'limit':limit}))
        return res
    if k=='okx':
        base='https://www.okx.com/api/v5/market/'
        return [base+p+'?'+urllib.parse.urlencode({'instId':sym,'bar':'5m','after':end,'limit':limit}) for p,sym in [(('' if live else 'history-')+'candles','BTC-USDT-SWAP'),(('' if live else 'history-')+'index-candles','BTC-USDT'),(('' if live else 'history-')+'mark-price-candles','BTC-USDT-SWAP')]]
    raise ValueError('VENUE')
def merge(k,results,start,end,observed):
    maps=[]
    for _,_,_,rows in results:
        m={}
        for r in rows:
            t=int(r[0])
            if not start<=t<end:continue
            if t%F or t+F>observed or (k=='bn' and int(r[6])!=t+F-1) or (k=='okx' and str(r[-1])!='1'):continue
            if t in m:raise ValueError('DUPLICATE_PUBLIC_BAR')
            m[t]=r
        maps.append(m)
    for t in sorted(set(maps[0])&set(maps[1])&set(maps[2])):
        a,b,c=[m[t] for m in maps]
        yield [t,*map(float,a[1:5]),float(a[5 if k=='bn' else 6]),float(a[7]),float(b[4]),float(c[4])]
def pull(db,k,start,end,live=False):
    if start%F or end%F or end<=start or end>now():raise ValueError('INVALID_RANGE')
    count=0
    clock_hash=verify_clock(db,k) if live else None
    # 100 rows supported by both exchange history endpoints; never substitute either venue.
    for lo in range(start,end,100*F):
        hi=min(lo+100*F,end)
        with concurrent.futures.ThreadPoolExecutor(3) as pool:
            rs=list(pool.map(lambda u:request(u,k),urls(k,lo,hi,(hi-lo)//F,live)))
        obs=max(a[1] for a in rs); keys=[]
        for url,received,raw,_ in rs:
            digest=sha(raw);keys.append(digest)
            db.execute('INSERT OR IGNORE INTO raw VALUES(?,?,?,?,?)',(digest,k,url,received,raw))
        proof=json.dumps(keys+([clock_hash] if clock_hash else []),separators=(',',':'))
        for r in merge(k,rs,lo,hi,obs):
            if not valid_row(r):continue
            source='public_live' if live and 0<=obs-int(r[0])-F<=60000 else 'public_archive'
            count+=insert(db,k,r,obs,source,proof)
        db.commit()
    return count
