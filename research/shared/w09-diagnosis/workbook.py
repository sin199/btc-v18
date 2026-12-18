"""Optional local handoff, generated from the validated CSVs. No external connections."""
import argparse
import csv
from datetime import datetime
import gzip
from pathlib import Path
import xlsxwriter

HERE = Path(__file__).resolve().parent
POLICY = dict(Archive='V19 原版',Fill='V19 仅补时点',Clean='V19 重建',Rolling='滚动门槛',
              PriceArchive='V18 量价原版',PriceFill='V18 仅补时点',PriceClean='V18 量价重建',
              Direction='仅改方向',NetOnly='净值过滤',V20='V20 最近邻',NoFlow='不含主动量',
              Confirm='仅同向确认',Skip='逆势观望',Follow='改为顺势')
LABELS = dict(venue={'bn':'币安','okx':'OKX'},policy=POLICY,base=POLICY,
              period={'main':'90 天','prior':'较早 180 天','tail':'末 2 天'},
              side={'1':'多','-1':'空','0':'合计'},
              window=dict(has_first='有首次事件',no_rolling_1pct='无滚动 1% 异动',repeat_only='仅重复异动'),
              reason=dict(hit='命中',duplicate='同向已配对',opposite_window='仅反向窗口',
                          after_start='已启动',lost_on_delay='延迟后余幅不足',insufficient_move='剩余空间不足',
                          no_event='无首次事件',no_window='无合规窗口',missing='缺少输入',
                          below_or_tie='未过线或同分',opposite_only='仅反向过线',cooldown='冷却',
                          used='已占用',filtered='候选过滤'))
LABELS['early_reason'] = LABELS['reason']
NAMES = dict(venue='市场',period='样本',policy='方法',base='对照',side='方向',lag='滞后根数',
             sent='提醒',events='事件',hits='命中',early='提前命中',signal_accuracy='发信正确率',
             accuracy='入场正确率',false_rate='误报率',miss_rate='漏报率',recall='捕捉率',
             gross_bp='扣费前 bp',net_bp='净均值 bp',positive='净正比例',utc='收盘 UTC',i='发信序号',
             entry='延迟入场',close='发信价',finish='到期价',reason='普通归因',early_reason='提前归因',
             from_signal='发信正确',correct='入场正确',hit='首次命中',window='后续窗口',
             same_1pct='同向达 1%',adverse_1pct='反向达 1%',held_1pct='到期保留 1%',
             e='事件序号',first='启动序号',slots='可选时点数',early_slots='提前时点数',
             valid='有效时点',above='过线',same='同向过线',any_call='实际触发',delay='延迟分钟',
             fee='单边费 bp',slip='滑点 bp',at_entry='入场 UTC',at_expiry='到期 UTC')
PERCENT = set('signal_accuracy accuracy false_rate miss_rate recall positive'.split())


def read(name):
    reader = gzip.open if name.endswith('.gz') else open
    with reader(HERE/name,'rt',encoding='utf-8') as f:
        yield from csv.DictReader(f)


def value(key,x):
    if key in LABELS:
        return LABELS[key][x]
    if not x:
        return None
    if x in ('True','False'):
        return '是' if x=='True' else '否'
    if x.endswith('Z'):
        return x[:-1].replace('T',' ')
    return float(x)


def report(path):
    if path.exists():
        raise FileExistsError(path)
    with xlsxwriter.Workbook(path) as book:
        book.set_properties({'title':'BTC 永续 · V19 误报与漏报复核','created':datetime(2026,12,18)})
        def style(**kwargs):
            return book.add_format(dict(font_name='Microsoft YaHei',font_size=10,valign='vcenter',**kwargs))
        title = style(bold=True,bg_color='#102B44',font_color='#FFFFFF',indent=1)
        note = style(bg_color='#E7F6F3',font_color='#075A54',indent=1)
        header = style(bold=True,bg_color='#156765',font_color='white',align='center')
        forms = {(alt,t):style(bg_color=bg,font_color='#15364D',align='center',num_format=fmt)
                 for alt,bg in enumerate(('#FFFFFF','#EFF5F9'))
                 for t,fmt in [('pct','0.00%'),('bp','0.00;[Red](0.00);0.00'),('plain','General')]}
        total = 'venue period policy side sent events hits early recall false_rate miss_rate signal_accuracy accuracy net_bp'
        def table(sheet,caption,hint,source,keys,pick,top=3):
            tab = book.add_worksheet(sheet)
            tab.hide_gridlines(2)
            tab.set_tab_color('#156765')
            tab.set_zoom(90)
            fields = keys.split()
            for j,key in enumerate(fields):
                width = 24 if key in ['utc','at_entry','at_expiry','reason','early_reason','window'] else (
                    19 if key in ['policy','base','period'] else 15)
                tab.set_column(j,j,width)
                name = NAMES[key]
                if sheet=='发信明细' and key=='net_bp':
                    name = '单条净 bp'
                if sheet=='异动明细' and key=='utc':
                    name = '终点 UTC'
                tab.write(2,j,name,header)
            tab.merge_range(0,0,0,len(fields)-1,caption,title)
            tab.merge_range(1,0,1,len(fields)-1,hint,note)
            for r,h in enumerate([32,28,26]):
                tab.set_row(r,h)
            tab.freeze_panes(3,top)
            count = 0
            for data in read(source):
                if not pick(data):
                    continue
                for j,key in enumerate(fields):
                    t = 'pct' if key in PERCENT else ('bp' if key.endswith('_bp') else 'plain')
                    tab.write(count+3,j,value(key,data[key]),forms[count%2,t])
                tab.set_row(count+3,20)
                count += 1
            tab.autofilter(2,0,count+2,len(fields)-1)
            tab.set_landscape()
            tab.repeat_rows(0,2)
            tab.fit_to_pages(1,0)
            print(sheet,count)
        table('结论','BTC 永续   /   V19 方向与异动复核     ·     2026-09-17 至 12-15 UTC',
              '保留原版模拟。V20 和滚动门槛丢失大量命中。发信与延迟 5 分钟的方向分列，每边 5 + 2 bp，净均值未计资金费。',
              'results/summary.csv',total,lambda r:r['period']=='main' and r['side']=='0' and
              r['policy'] in ('PriceArchive','Archive','Fill','Clean','Rolling','V20'))
        table('发信明细','01   /   90 天主段逐条提醒     ·     按市场、方法、方向筛选',
              '“无首次事件”包含重复异动。后续窗口、同向及反向 1% 只用于到期复核。首次命中和方向正确分别计算。',
              'audit/paths.csv','venue policy utc side i reason window from_signal correct net_bp close at_entry entry at_expiry finish hit early same_1pct adverse_1pct held_1pct',
              lambda r:True)
        table('异动明细','02   /   普通命中与提前命中分开核对     ·     90 天主段',
              '发信序号可关联同所、同方法提醒。空白表示未命中。提前要求为收到后距启动至少 10 分钟。',
              'results/events.csv.gz','venue policy utc side e first i reason early_reason slots early_slots valid above same any_call',
              lambda r:r['period']=='main' and r['policy'] in ('Archive','Clean','PriceClean','V20','Rolling'))
        table('多空与分期','03   /   12 种方法、三段历史与多空分组',
              '主段 90 天，前段 180 天，末段 12 月 16、17 日。重建版只使用本模型必需输入。无发信的正确率与净值留空。',
              'results/summary.csv',total+' gross_bp positive',lambda r:True)
        table('费滑与延迟','04   /   压力测试     ·     动作保持不变',
              '手续费、滑点均按单边基点。延迟后在对应五分钟开盘模拟进入，原收盘后 60 分钟退出。零延迟仅作理想参照。',
              'results/stress.csv','venue period policy side delay fee slip sent accuracy positive net_bp',lambda r:True)
        table('逆势检验','05   /   追加检验     ·     仅使用发信时或再滞后一根的已知异动',
              '在原有时点观望或顺势改向。保留原有冷却。该假说来自同段样本，结果仅作探索。',
              'follow/summary.csv',total.replace('period policy','period base policy lag'),lambda r:True)


if __name__=='__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',required=True,type=Path)
    report(parser.parse_args().output)
