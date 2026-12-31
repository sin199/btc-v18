"""Export strictly scoped raw evidence and results. Never read browser storage or a live feed."""
import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory
import time
import zipfile

import attest
import audit_diagnostics
import diagnostics
from evidence_rows import issue_list, require, tables
import independent
import score
from verify_package import verify_manifest

HERE=Path(__file__).resolve().parent
FORM='research/shared/v23/d7/'
PROOF_FOLDERS={
    'attempts':r'[0-9]{13}-[1-9]\.json',
    'issues':r'okx-[0-9]{13}\.json',
    'receipts':r'okx-[0-9]{13}\.json',
    'missing':r'okx-[0-9]{13}\.json',
    'errors':r'[0-9]{13}-[1-9]\.json',
    'pairs':r'[0-9]{13}-[0-9]{2}\.json',
    'pair-errors':r'[0-9]{13}-[0-9]{2}-[1-5]\.json',
}
TOP={'funding.json','final-funding-mark.json'}
SAFE_KEYS={'url','requested','status','received','sha256','body'}
RAW_URL=re.compile(
    r'https://www\.okx\.com/api/v5/(?:public/time|'
    r'public/funding-rate-history\?instId=BTC-USDT-SWAP&limit=10|'
    r'market/(?:index-|mark-price-)?candles\?instId=BTC-USDT(?:-SWAP)?&bar=5m&after=\d{13}&limit=(?:289|97|1)|'
    r'market/trades\?instId=BTC-USDT-SWAP&limit=(?:1|5)|'
    r'market/history-trades\?instId=BTC-USDT-SWAP&type=(?:2&after=\d{13}&limit=1|1&(?:before=\d+&)?after=\d+&limit=2))')
SENSITIVE=re.compile(r'authorization|set-cookie|\\?["\'](?:token|cookie|password|username|email|headers|'
                     r'api[-_]?key|secret|address|accessToken|proxy|account)["\']|'
                     r'Bearer\s+|@[a-z0-9-]{1,63}\.|/workspace/|/home/|/Users/|<html|<script',re.I)
META=set('scope baseCommit lock venue symbol bar attempt started slot'.split())
ALLOWED={
    'attempts':META,
    'errors':META | set('startSha failed reason source'.split()),
    'issues':META | set('startSha status asOf barsReceived ready deviceIssued issued auxFailure quote '
                        'd1 g2 context g3 calls source'.split()),
    'missing':set('scope venue symbol bar lock reason recorded'.split()),
    'receipts':set('bar file hash lock issued saved savedExchange valid'.split()),
    'pairs':set('bar issued issueSha256 due offset pages previous next'.split()),
    'pair-errors':set('bar issued issueSha256 due offset pages attempt failed error'.split()),
    'funding.json':{'pages'},
    'final-funding-mark.json':SAFE_KEYS | {'purpose','event'},
}
COPY_FILES=('PLAN.md','SCORING.md','DIAGNOSTICS.md','AUDIT.md','LOCK.sha256','CHECKS.sha256',
            'TIMESTAMPS.md','attest.py','initial-digests.tsv','evidence_rows.py','independent.py','audit_diagnostics.py','verify_package.py')


def digest(body):
    return hashlib.sha256(body).hexdigest()


def write_index(folder,output):
    now=min(time.time_ns()//1000000,score.CUTOFF)
    require(now>=score.SLOTS[-1]+90000,'last registration window still open')
    summary=score.verify(folder)
    diagnostics.check_anchors(folder)
    require(not output.exists(),'would overwrite index')
    with output.open('xb') as stream:
        stream.write(issue_list(folder,now))
    print(json.dumps(summary))


def validate(folder,primary,extra,*,preview=False,index=None):
    """Check the exact raw bytes, both independent auditors and every headline displayed."""
    report=score.read(primary/'report.json')
    meta=report['summary']
    require(meta['final'] is (not preview),'use preview for interim evidence only')
    now=meta['asOf']
    require(type(now) is int and now<=min(time.time_ns()//1000000,score.CUTOFF),'future snapshot')
    audit=score.verify(folder)
    require(diagnostics.check_anchors(folder)==4,'initial receipt mismatch')
    checked=independent.audit(folder,primary)
    cross=audit_diagnostics.audit(folder,primary,extra)
    obs,defects=score.inputs(folder,now)
    fees=score.funding(folder,obs,now)
    reference,groups=score.statistics(obs,defects,fees,now,final=not preview)
    require(json.loads(json.dumps(reference,allow_nan=False))==report,'report differs from replay')
    with TemporaryDirectory() as temp:
        rebuilt=Path(temp)/'result'
        score.export(rebuilt,reference,groups,obs,defects)
        for key in ('issues.csv','observations.csv','report.json'):
            require((rebuilt/key).read_bytes()==(primary/key).read_bytes(),'altered export '+key)
    brief=score.read(extra/'diagnostics.json')
    require(audit==brief['verified'] and brief['anchored']==4 and brief['scope']=='diagnostics only',
            'verification counts')
    metrics,rows=diagnostics.create(obs,groups)
    require(metrics==brief['metrics'] and len(rows)==brief['rows'],'diagnostic replay')
    exports,states=tables(folder,now)
    require(audit['pairs']==checked['distinct_pairs']==states.get('verified',0),'priced count')
    require(audit['verified']==checked['verified']==cross['bars']==len(obs),'signed count')
    external=None
    if not preview:
        require(index and index.read_bytes()==exports['issues.tsv'],'check fixed complete index')
        require(states.get('pending',0)==0,'open targets')
        exports['commitments.tsv']=(HERE/'commitments.tsv').read_bytes()
        exports['timestamps.json']=(index.parent/'timestamps.json').read_bytes()
        stamps=json.loads(exports['timestamps.json'])
        external=attest.tally(exports['issues.tsv'],exports['commitments.tsv'],
                              (HERE/'initial-digests.tsv').read_bytes(),stamps['events'])
        require(external==stamps['verification'] and external['accepted']==len(obs),'batch timestamps')
    return dict(report=report,brief=brief,states=states,checked=checked,cross=cross,exports=exports,obs=obs,external=external)


def check_attachment(data,group):
    """Allow only public OKX request URLs. Exclude any unreviewable HTTP error page."""
    raw=data.decode('utf8')
    require(not SENSITIVE.search(raw),'sensitive content')
    row=json.loads(raw)
    require(isinstance(row,dict),'non-object')
    require(set(row)<=ALLOWED[group],'unrecognised field')
    if 'bar' in row:
        require(row['bar'] in score.SLOTS,'outside study')
    if 'lock' in row:
        require(row['lock']==independent.LOCK,'other protocol')
    if 'venue' in row:
        require(row['venue']=='okx' and row.get('symbol')=='BTC-USDT-SWAP','other instrument')
    if group=='final-funding-mark.json':
        require(set(row)==SAFE_KEYS|{'purpose','event'},'mark keys')
        pages=[{k:row[k] for k in SAFE_KEYS}]
    else:
        pages=row.get('source',row.get('pages',[]))
    require(isinstance(pages,list),'bad pages')
    for p in pages:
        require(isinstance(p,dict) and set(p)<=SAFE_KEYS and RAW_URL.fullmatch(p['url']),
                'unapproved URL or request data')
        if 'body' in p:
            require(digest(p['body'].encode())==p['sha256'] and not SENSITIVE.search(p['body']),'body check')
            content=json.loads(p['body'])
            require(isinstance(content,dict) and set(content)<=set(('code','data','msg')) and
                    isinstance(content.get('data'),list),'nonmarket response')
    return row


def select_attachments(ledger):
    """Whitelist directories and names; never archive checkout contents or raw environment logs."""
    public={}
    omitted=[]
    for group in [*sorted(PROOF_FOLDERS),*sorted(TOP)]:
        folder=ledger/group
        if not folder.exists():
            continue
        require(not folder.is_symlink(),'symlink folder')
        for p in ([folder] if group in TOP else sorted(folder.iterdir())):
            if group not in TOP:
                require(re.fullmatch(PROOF_FOLDERS[group],p.name),'unexpected attachment name')
            require(p.is_file() and not p.is_symlink() and p.stat().st_size<1000000,'unsafe attachment')
            name=p.relative_to(ledger).as_posix()
            b=p.read_bytes()
            try:
                r=check_attachment(b,group)
            except (ValueError,TypeError,KeyError) as e:
                if group not in ('errors','pair-errors'):
                    raise ValueError(name+': public evidence review required') from e
                omitted.append(dict(path=name,sha256=digest(b),reason='request failure excluded from public export'))
                continue
            if group in ('errors','issues'):
                key=str(r['bar'])+'-'+str(r['attempt'])+'.json'
                require(digest(public['ledger/attempts/'+key])==r['startSha'],'attempt digest')
            public['ledger/'+name]=b
    return public,omitted


def readme(report,states,ref,excluded,external):
    meta=report['summary']
    status='仅内部测试，尚未到期' if not meta['final'] else '完整窗口，主判'+('通过' if report['outcome']['passed'] else '未通过')
    note=(f"按 GitHub 现有检查的服务端建立时间，{external['confirmed']}/{external['accepted']} 份合格原件的摘要早于各自最早 30 分钟目标。"
          if external else '临时试算未核对全窗口的远端时间。')
    return f"""# V23 D7 · OKX BTC-USDT-SWAP 逐笔复核包

{status}。北京时间 2026-12-31 17:00 至 2027-01-01 15:00，每五分钟一个位置，预定 265 组。核验截止 {score.beijing(meta['asOf'])}。合格原件 {meta['issues']} 组。18 个取价偏移共取得 {states.get('verified',0)} 对相邻成交，缺测 {states.get('missing',0)}，等待 {states.get('pending',0)}。币安公共接口在本次环境返回 HTTP 451，没有借用其他交易所的价格。

研究机按交易所校准时间签发，不代表用户浏览器实际首显、连续展示或真实交易。未模拟手机撤回。各时点高度重叠，样本不足一天，不能当稳定胜率。{note}这是摘要到达的上界，不是每条首显毫秒的外部证明。本包不包含任何用户浏览器账本。

## 查看方式

- issues.tsv 包含全部预定位置和每份原件、收据的 SHA-256。initial-digests.tsv 是预先公布的首四份摘要。完整包另附 commitments.tsv 和 timestamps.json，含其余位置的批次摘要与 GitHub 运行记录元数据。ledger 目录按原字节保存公开签发和逐笔证据。异常响应排除 {excluded} 份，见 omitted.json。独立存档的最后一份标记价只做资金计价。
- trades.csv 每行是一组原件的一个目标时点，保留目标、前后成交编号和毫秒、报价和收到证据的时间。第一笔必须满足前笔严格早于目标，首笔落在目标至其后 15 秒，且编号相邻。时间均以 Unix 毫秒表示。
- score/report.json 包含预定主判、同批基准、区块重抽、成本和非重叠抽样。observations.csv 的 display 指研究签发时可见的同所报价。first、delay2、delay5 分别按签发后首笔、晚 2 分钟及晚 5 分钟首笔起算。真实成交迟到毫秒不顺延名义终点。
- diagnostics/diagnostics.json 及 directions.csv 是解释用补充分析。延期持满与第五分钟至原终点分开。每五分钟的最好价差不能当作可成交收益。完整协议见 PLAN.md、SCORING.md 和 DIAGNOSTICS.md。

## 离线验证

先核对外部公布的压缩包 SHA-256。完整解压，从解压目录运行以下命令。使用 Python 3.12 和 NumPy。无需账户、网络或在线行情。

```sh
python -B verify_package.py
```

该命令检查文件摘要、逐笔编号、签发证据、两批索引、表格及方向、费用、延迟和补充指标。它不重新拟合权重或独立重抽区块。SHA256SUMS 为包内清单，LOCK.sha256 和 CHECKS.sha256 只用于以下研究仓库的源文件。原模型复放及完整计分可从[研究源码](https://github.com/sin199/btc-v18/tree/{ref}/{FORM})运行。使用同一版分支和完整 Git 历史，按以下参数重放，输出目录必须是新路径。

```sh
node verify.mjs "$bundle"
python -B score.py "$bundle" "$result" --asof {meta['asOf']}{' --final' if meta['final'] else ''}
python -B independent.py "$bundle" "$result"
python -B diagnostics.py "$bundle" "$result" "$diagnostics"
python -B audit_diagnostics.py "$bundle" "$result" "$diagnostics"
```

其中 bundle 指本包中的 ledger，result 和 diagnostics 指两个新的空白输出路径。两个实现来自同一研究窗口，未做独立人员盲审。
""".encode('utf8')


def source_ref(preview):
    ref=subprocess.check_output(['git','rev-parse','HEAD'],cwd=HERE,text=True).strip()
    if not preview:
        require(not subprocess.check_output(['git','status','--porcelain','--','.'],cwd=HERE),
                'uncommitted source')
        subprocess.run(['git','merge-base','--is-ancestor',ref,'origin/research/shared'],check=True,cwd=HERE)
    return ref


def package(ledger,primary,extra,checked,output,*,preview=False):
    report=checked['report']
    require(report['summary']['final'] is (not preview),'wrong use of draft data')
    require(not output.exists(),'destination exists')
    ref=source_ref(preview)
    raw,omitted=select_attachments(ledger)
    files={**raw,**checked['exports']}
    for name in COPY_FILES:
        files[name]=(HERE/name).read_bytes()
    for sub,folder,names in [('score',primary,['issues.csv','observations.csv','report.json']),
                             ('diagnostics',extra,['diagnostics.json','directions.csv'])]:
        for name in names:
            files[sub+'/'+name]=(folder/name).read_bytes()
    files['omitted.json']=(json.dumps(omitted,indent=2)+'\n').encode()
    files['README.md']=readme(report,checked['states'],ref,len(omitted),checked['external'])
    files['SHA256SUMS']=''.join(f'{digest(b)}  {k}\n' for k,b in sorted(files.items())).encode('utf8')
    dt=datetime.fromtimestamp(report['summary']['asOf']/1000,timezone.utc).timetuple()[:6]
    with zipfile.ZipFile(output,mode='x') as z:
        for name,body in sorted(files.items()):
            info=zipfile.ZipInfo(name,date_time=dt)
            info.create_system=3
            info.external_attr=0o100644<<16
            z.writestr(info,body,compress_type=zipfile.ZIP_DEFLATED,compresslevel=7)
    with TemporaryDirectory() as tmp:
        root=Path(tmp)
        with zipfile.ZipFile(output) as z:
            require(z.testzip() is None and sorted(z.namelist())==sorted(files),'broken archive')
            z.extractall(root)
        require(verify_manifest(root)==len(files)-1,'file count')
        subprocess.run([sys.executable,'-B','verify_package.py'],cwd=root,check=True)
    print(json.dumps(dict(sha256=digest(output.read_bytes()),bytes=output.stat().st_size,
                          omitted=len(omitted),commit=ref,draft=preview)))


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    commands=parser.add_subparsers(dest='task',required=True)
    p=commands.add_parser('lock-index')
    p.add_argument('ledger',type=Path)
    p.add_argument('output',type=Path)
    p=commands.add_parser('export')
    for name in ('ledger','score','extra','output'):
        p.add_argument(name,type=Path)
    p.add_argument('--index',type=Path)
    p.add_argument('--preview',action='store_true')
    args=parser.parse_args()
    if args.task=='lock-index':
        write_index(args.ledger,args.output)
    else:
        data=validate(args.ledger,args.score,args.extra,preview=args.preview,index=args.index)
        package(args.ledger,args.score,args.extra,data,args.output,preview=args.preview)
