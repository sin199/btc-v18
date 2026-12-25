"""Create an offline, read-only direction evidence pack from three clean evidence trees."""
import argparse
import json
from pathlib import Path
from shutil import copyfile
from subprocess import check_output
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile

from check_export import STUDIES, check, digest, verify


HERE = Path(__file__).resolve().parent
GUIDE = """V23 · OKX BTC-USDT-SWAP 方向核验

打开 V23.html 切换样本与期限，或用 V23.xlsx 的“准确率”“逐条原件”工作表。
V23.csv 包含每个预定位置的三个期限。表内时间为北京时间，原件为 Unix 毫秒。
请将完整压缩包解压到同一目录后阅读。可选离线核对只需要 Python 3.10 以上版本。

    python -B check_export.py

核对程序不访问网络、交易账户或模型。它从签发原件取回当时的涨跌判断，
按同所起点和相邻到期成交重新计算方向分数，再和 CSV 按样本、位置、期限逐一核对。
SHA256.json 只用于发现包内文件变化。要验证首次 Git 提交，须另行检出下列证据分支。
远端回读时间为研究程序保留的记录，无法证明用户亲眼看见的时刻。

main 为主批，D1 与 D2 同时签发。预定 264 组，漏发 10 组。254 份原件中有 3 份的远端回读迟于首次到期。
later 为修正副批，三版本共用 D3 签发时刻。206 组有原件，漏发 8 组。与主批时段重叠。
common 为次日复核，前两批全部到期后起算，三版本同时签发，48 组有原件。
同一批的三个期限互相重叠，五分钟间隔的相邻结果也大量重叠。不得将各表加总作为独立样本。

各样本目录内，issues 为原始签发，answers 为到期成交，batches 和 receipts.json 为首次存证记录，
events.csv 为采集时钟，crosscheck.jsonl.gz 为另取的逐笔成交页。report 内有各批计分、分组和审计表。
comparison 目录单列时间差异、延续与反转、30 分钟后续核查。短时准确率不能解释为稳定胜率。
"""


def git(folder,*args):
    return check_output(['git','-C',str(folder),*args],text=True).strip()


def pack(files,ledgers,out):
    with TemporaryDirectory() as tmp:
        base = Path(tmp)
        def add(source,dest):
            target = base/dest
            check(not source.is_symlink() and source.is_file() and not target.exists(),str(source))
            target.parent.mkdir(exist_ok=True,parents=True)
            copyfile(source,target)

        def reports(folder,dest):
            for path in sorted(folder.rglob('*')):
                if path.is_file() and path.suffix in ('.csv','.json'):
                    add(path,dest/path.relative_to(folder))

        for name in ('V23.html','V23.xlsx','V23.csv'):
            add(files/name,name)
        add(HERE/'check_export.py','check_export.py')
        reports(HERE/'report',Path('comparison'))
        guide = GUIDE+'\n研究说明与证据版本\n'
        repo = 'https://github.com/sin199/btc-v18/tree/'
        prefix = '/research/shared/v23/paired/'
        guide += repo+git(HERE,'rev-parse','HEAD')+prefix+'\n'
        for (key,*_),path,sub in zip(STUDIES,ledgers,('','d3/','confirmation/'),strict=True):
            check(not git(path,'status','--porcelain','--','.'),'uncommitted evidence')
            commit = git(path,'rev-parse','HEAD')
            guide += key+'  '+repo+commit+prefix+sub+'window\n'
            for name in git(path,'ls-files','--','.').splitlines():
                if name in ('events.csv','receipts.json','crosscheck.jsonl.gz') or (
                        Path(name).parent.as_posix() in ('answers','issues','batches') and name.endswith('.json')):
                    add(path/name,Path(key)/name)
            reports(HERE.parent/sub/'report',Path(key)/'report')
        (base/'说明.txt').write_text(guide,encoding='utf-8-sig')
        manifest = {p.relative_to(base).as_posix():digest(p) for p in sorted(base.rglob('*')) if p.is_file()}
        (base/'SHA256.json').write_text(json.dumps(manifest,indent=2,ensure_ascii=False)+'\n',encoding='utf-8')
        verify(base)
        with ZipFile(out,'x',compression=ZIP_DEFLATED,compresslevel=7) as z:
            for name in [*manifest,'SHA256.json']:
                z.write(base/name,name)
        with ZipFile(out) as z:
            check(z.testzip() is None and len(z.infolist())==len(manifest)+1,'archive error')
            print(len(z.infolist()),'files',out)


if __name__=='__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('files',type=Path)
    ap.add_argument('ledger',type=Path,nargs=3)
    ap.add_argument('out',type=Path)
    a = ap.parse_args()
    pack(a.files,a.ledger,a.out)
