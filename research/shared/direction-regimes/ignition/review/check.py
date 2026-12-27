"""Read back the public workbook using independent market prices and row-indexed checks."""
from datetime import datetime,timedelta,timezone
from pathlib import Path
from zipfile import ZipFile
import sys
import pandas as pd
import openpyxl
from first_move.review.readback import compare
from premium.files import check,dump,require_files
from ..gate import ROOT,verify

WINDOW={'主窗':'primary','近期':'recent'}
SIDE={'多':'long','空':'short','全部':'all'}
RESTART={'完整恢复':'full','每条恢复':'every_row','只恢复发出':'sent_only','清空排名':'empty'}
METHOD={'A 波动':'A','W 启动':'W','H 旧主组':'H','V 振幅':'V','U 合并':'U','B 隔条':'B'}
ACT={'send':'发出','reject':'筛掉','cooldown':'冷却'}
LABEL={'两档触线':'activity','提前机会':'launch','提前且对':'early_both',
       '3分终点对':'end3','6分终点对':'end6','机会内判对':'if_launch'}


def check_inputs(x):
    clocks=pd.read_csv(ROOT/'locked/states.csv.gz').set_index('t')
    flags=pd.read_csv(ROOT.parent/'first_move/quality/results/exposure.csv.gz').set_index('t')
    prices=pd.read_csv(ROOT.parent/'premium/arrival/grid.csv.gz')
    sec=prices[prices.t.isin(clocks.index)&prices.lag.isin([180,360])].set_index(['t','lag']).to_dict('index')
    old=pd.read_csv(ROOT.parent/'first_move/results/ledger.csv.gz').query("model=='O'")
    truth=old.set_index(['t','lag']).to_dict('index')
    rec=pd.read_csv(ROOT/'recovery/results/states.csv.gz').set_index(['t','mode']).reason.to_dict()
    signed=0
    for name in ['候选与取价','筛选决定']:
        needed=set(clocks.index)
        for line in x[name].iter_rows(min_row=4,values_only=True):
            dt=line[0]
            stamp=int(dt.replace(tzinfo=timezone.utc).timestamp()*1000)
            needed.remove(stamp)
            v=clocks.loc[stamp]
            part='主窗' if dt<datetime(2026,6,1) else '近期'
            prefix=[dt,v.panel,part,'多' if v.O==1 else '空',ACT[v.W_state]]
            if name=='筛选决定':
                values=[v['hist'],v.W_below,v.W_below/v['hist'] if v['hist'] else None]
                values.extend(ACT[v[k+'_state']] for k in 'AVUBH')
                values.extend(ACT[rec[stamp,m]] for m in ['full','sent_only','empty'])
            else:
                first,second=[sec[stamp,d] for d in (180,360)]
                a,b=[truth[stamp,d] for d in (180,360)]
                def direction(z):
                    change=v.O*(z['end']-z['entry'])
                    return '对' if change>0 else '错' if change<0 else '平'
                def clean(z):
                    return z['pre_sec']==-1 and 300<=z['hit_sec']<1800 and (z['end']-z['entry'])*z['first_side']>0
                event='无机会'
                if clean(a) and clean(b) and first['side']==second['side']:
                    event='提前对' if first['side']==v.O else '提前反'
                values=[direction(first),direction(second),'是' if first['side'] and second['side'] else '否',event]
                values.extend(z[key]/100 for z in (first,second) for key in ('entry','end'))
                values.extend([a['net_bp'],b['net_bp'],'待核' if flags.at[stamp,'flag'] else '正常',dt+timedelta(hours=8)])
                signed+=int(v.W_state=='send')
            compare(line,prefix+values)
        check(not needed,'missing time')
    check(signed==850,'W count')


def table(file,keys):
    return pd.read_csv(ROOT/file).set_index(keys.split()).to_dict('index')


def audit(file,out):
    verify('RESULTS','LOCK','RANK_RESULTS','RESTART_RESULTS')
    require_files('ARRIVAL_GRID')
    with ZipFile(file) as z:
        check(z.testzip() is None,'workbook integrity')
        for path in z.namelist():
            check(not any(t in path for t in ('vbaProject','externalLinks','connections.xml')),'external part')
            if path.endswith('.rels'):
                check(b'TargetMode="External"' not in z.read(path),'external file')
            if path.startswith('xl/worksheets/') and path.endswith('.xml'):
                check(b'<f>' not in z.read(path) and b'<f ' not in z.read(path),'unexpected formula')
    x=openpyxl.load_workbook(file,read_only=True,data_only=False)
    check(x.sheetnames==['研究结论','候选与取价','筛选决定','分组','月度','漏报','逐秒','重启核验','排序'],'tabs')
    check(all(s.sheet_state=='visible' for s in x),'all tabs visible')
    check_inputs(x)
    summary=table('results/summary.csv','window method lag side')
    monthly=table('results/monthly.csv.gz','window method lag month')
    wave=table('results/recall.csv','window method lag edge side')
    latency=table('results/seconds.csv.gz','window method lag')
    reboot=table('recovery/results/totals.csv','window mode')
    rank=pd.read_csv(ROOT/'ranking/results/summary.csv').query("section=='all' and sample=='all'")
    auc=rank.set_index(['window','metric','score']).to_dict('index')
    def review(name):
        yield from x[name].iter_rows(min_row=4,values_only=True)
    def cmp(row,r,cols):
        compare(row,[r[k] for k in cols.split()])
    cover=list(x['研究结论'].values)
    check(set(v[0] for v in cover[4:10])==set(METHOD),'all model labels')
    for name,*values in cover[4:10]:
        a,b=[summary['primary',METHOD[name],lag,'all'] for lag in (180,360)]
        compare(values,[a['n'],a['right_rate'],b['right_rate'],a['activity_rate'],a['launch_rate'],a['early_both_rate']])
    for w,m,lag,d,*values in review('分组'):
        r=summary.pop((WINDOW[w],METHOD[m],lag,SIDE[d]))
        cmp(values,r,'n right right_rate both_end same opposite none activity launch early_both gross_bp net_bp stress_bp flag')
    for month,w,m,lag,*values in review('月度'):
        r=monthly.pop((WINDOW[w],METHOD[m],lag,month))
        cmp(values,r,'n right right_rate long_n long_right short_n short_right activity launch early_both net_bp')
    for w,m,lag,offset,d,*values in review('漏报'):
        r=wave.pop((WINDOW[w],METHOD[m],lag,offset,SIDE[d]))
        cmp(values,r,'waves hits wrong miss share')
    for w,m,lag,*values in review('逐秒'):
        r=latency.pop((WINDOW[w],METHOD[m],lag))
        r['rate']=r['right']/r['n']
        cmp(values,r,'n right rate low high robust')
    for w,kind,*values in review('重启核验'):
        r=reboot.pop((WINDOW[w],RESTART[kind]))
        cmp(values,r,'candidates changed_hist changed_reason send same_send extra miss under20')
    for w,k,s,*values in review('排序'):
        r=auc.pop((WINDOW[w],LABEL[k],s))
        cmp(values,r,'n paired_n positive pairs value low high valid_draws')
    check(not any([summary,monthly,wave,latency,reboot,auc]),'incomplete sheets')
    info=dict(worksheets=len(x.sheetnames),rows_by_sheet=[s.max_row-3 for s in list(x)[1:]],
              price_cells=4*1720,alert_candidates=1720,no_formulas_or_external_links=True)
    x.close()
    dump(info,out)
    print(info)


if __name__=='__main__':
    audit(*map(Path,sys.argv[1:]))
