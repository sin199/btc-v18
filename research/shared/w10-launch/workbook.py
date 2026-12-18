"""Build the optional offline Chinese review book from frozen tables."""
from datetime import datetime,timedelta
from pathlib import Path
import argparse
import csv
import gzip

import xlsxwriter

ROOT = Path(__file__).resolve().parent
METHOD = dict(Clean='V19 重建',Last='W10 末次窗口',Any='所有提前窗口',Price='去主动量',Cross='跨所分歧',
              NoOI='持仓对照',WithOI='加入持仓',Retime='沿用旧方向',Union='合并补位',Agree='同向补位',
              Guard='波动回退')
WHY = dict(below_or_tie='未过线或同分',missing='数据缺失',opposite_only='仅反向过线',cooldown='冷却',
           hit='命中',used='已配对其他事件',no_window='无可用窗口',filtered='过滤')
WORDS = dict(venue={'bn':'币安','okx':'OKX'},method=METHOD,period={'main':'90 天','prior':'此前 180 天',
             'tail':'末 2 天','extra':'新增 6 小时'},side={'1':'多','-1':'空','0':'全部'},
             Clean=WHY,Last=WHY,Union=WHY,Agree=WHY,Guard=WHY,reason=dict(hit='匹配',duplicate='此前已匹配',
             no_event='无首次事件',after_start='已启动',opposite_window='仅反向有窗口',
             lost_on_delay='延迟后不足',insufficient_move='余幅不足'))
LABEL = dict(venue='市场',period='样本',method='方法',side='方向',sent='发信',events='事件',hits='命中',
             early='提前命中',early_f1='提前 F1',accuracy='入场正确率',signal_accuracy='发信正确率',
             recall='捕捉率',false_rate='误报率',miss_rate='漏报率',net_bp='净均值 bp',
             gross_bp='毛均值 bp',utc='UTC 收盘',i='信号序号',e='事件序号',first='启动时间 UTC',
             windows='提前时点数',Clean='V19 重建',Last='W10 末次窗口',Union='合并补位',Agree='同向补位',
             Guard='波动回退',close='收盘价',entry='模拟入场',finish='到期收盘',correct='入场正确',
             from_signal='发信正确',reason='普通匹配归因',hot='高波动',cap='波动界限 bp',sigma='波动 bp',
             last_ratio='分数 / 门槛',ready='输入完整',delay='入场延迟分',fee='单边费 bp',slip='滑点 bp',
             funding_bp='资金费影响 bp',funded_net_bp='含资金费 bp',added='新增时点',displaced='被挤占',
             early_gained='提前新增',early_lost='提前丢失',false_delta='未匹配增量',old='原有提醒',new='当前提醒')
RATES = set('accuracy signal_accuracy early_f1 false_rate miss_rate recall last_ratio'.split())


def read(path):
    opener = gzip.open if path.endswith('.gz') else open
    with opener(ROOT/path,'rt',encoding='utf-8') as f:
        yield from csv.DictReader(f)


def rows(name):
    yield from read('results/'+name)
    for folder,allowed in [('supplement',('Agree','Union')),('guard',('Guard',))]:
        for r in read(folder+'/'+name):
            if r['method'] in allowed:
                yield r


def convert(col,v):
    if v=='':
        return None
    if col in WORDS:
        return WORDS[col][v]
    if v in ('False','True'):
        return '是' if v=='True' else '否'
    if col=='utc':
        return datetime.strptime(v,'%Y-%m-%dT%H:%MZ')
    if col=='first':
        return datetime(2025,12,16)+timedelta(minutes=(int(v)+1)*5)
    return float(v)


def make(dest):
    if dest.exists():
        raise FileExistsError(dest)
    with xlsxwriter.Workbook(dest) as book:
        book.set_properties(dict(title='W10 · BTC 永续启动窗口',created=datetime(2026,12,18)))
        def style(**kw):
            return book.add_format(dict(font_name='Microsoft YaHei',font_size=10,valign='vcenter',**kw))
        title = style(bold=True,font_color='white',bg_color='#132C44',indent=1)
        hint = style(font_color='#184A45',bg_color='#E5F3ED',indent=1)
        header = style(bold=True,bg_color='#15665E',font_color='#FFFFFF',align='center')
        fmts = {(j,k):style(bg_color=bg,font_color='#152E45',num_format=s,align='center')
                for j,bg in enumerate(['white','#F0F5F8'])
                for k,s in [('bp','0.00;[Red](0.00);0.00'),('time','yyyy-mm-dd hh:mm'),
                            ('pct','0.00%'),('n','General')]}
        def tab(name,caption,tip,cols,items):
            fields = cols.split()
            w = book.add_worksheet(name)
            w.hide_gridlines(2)
            w.set_zoom(90)
            w.set_tab_color('#16675E')
            w.freeze_panes(3,3)
            w.merge_range(0,0,0,len(fields)-1,caption,title)
            w.merge_range(1,0,1,len(fields)-1,tip,hint)
            for j,key in enumerate(fields):
                wide = key in ('utc','first','method','reason','Last','Clean','Union','Agree','Guard')
                w.set_column(j,j,22 if wide else 15)
                label = '净变化 bp' if key=='net_bp' and name=='逐条复核' else LABEL[key]
                w.write(2,j,label,header)
            for r,height in enumerate((32,26,24)):
                w.set_row(r,height)
            for r,row in enumerate(items,3):
                for j,key in enumerate(fields):
                    form = ('time' if key in ('utc','first') else 'pct' if key in RATES else
                            'bp' if key.endswith('_bp') or key in ('cap','sigma') else 'n')
                    w.write(r,j,convert(key,row[key]),fmts[r%2,form])
                w.set_row(r,20)
            w.autofilter(2,0,r,len(fields)-1)
            w.set_landscape()
            w.repeat_rows(0,2)
            w.fit_to_pages(1,0)
            print(name,r-2)
        common = 'venue method period side sent events hits early early_f1 recall false_rate miss_rate signal_accuracy accuracy net_bp'
        tab('主段对照','BTC 永续    /    W10 启动预测    ·    2026-09-17 至 12-15 UTC',
            'V19 重建为研究对照。候选均未通过替换检验。每边费 5 bp、滑点 2 bp，模拟延迟 5 分钟，T+60 分钟到期。',common,
            (a for a in rows('summary.csv') if a['period']=='main' and a['side']=='0'))
        tab('提前窗口','01   /   每次异动在哪一步漏掉',
            '主段每个事件只占一行。提前命中须在收到提醒后距离首次启动至少 600 秒。UTC 收盘列为事件终点。',
            'venue utc side e first windows Clean Last Union Agree',
            (a for a in read('supplement/transition.csv') if a['period']=='main'))
        tab('逐条复核','02   /   原时点与新时点逐条对照',
            '主段 V19 重建、W10、波动回退。无首次事件可能包含重复异动。资金费影响另列，正数表示收取。',
            'venue method utc i side reason early from_signal correct net_bp close entry finish funding_bp funded_net_bp',
            (a for a in rows('alerts.csv.gz') if a['period']=='main' and a['method'] in ('Last','Clean','Guard')))
        tab('原命中去向','03   /   V19 提前命中时，W10 在看什么',
            '分数 / 门槛以原提醒时点计算，100% 为过线。最右两列按该事件全部可选时点计算提前归因。',
            'venue period utc i e side sigma cap hot ready last_ratio Last Guard',read('guard/retention.csv'))
        tab('补位代价','04   /   补位与冷却挤占','新增时点包含冷却变化后出现的原版提醒。未匹配增量越小越好。',
            'venue method period old new added displaced early_gained early_lost false_delta',read('supplement/switch.csv'))
        tab('多空分期','05   /   各样本和多空方向','无提醒时正确率和净均值为空。持仓组仅测试 90 天主段，波动回退另核较早段。',
            common+' gross_bp',rows('summary.csv'))
        tab('执行压力','06   /   固定信号的延迟与费用情景','零分钟为理想情景。单边手续费与滑点按 bp，净均值未含资金费。',
            'venue method period side delay fee slip sent accuracy net_bp',rows('stress.csv'))


if __name__=='__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',type=Path,required=True)
    make(parser.parse_args().output)
