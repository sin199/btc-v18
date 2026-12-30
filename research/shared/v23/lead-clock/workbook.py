"""Render frozen LC01 CSVs to a static Chinese workbook and verify saved cells."""
from pathlib import Path
from datetime import datetime
import sys
import pandas as pd
import xlsxwriter
from openpyxl import load_workbook

HERE = Path(__file__).resolve().parent
MODELS = {'A':'全部原候选','L':'量价与时段','V':'仅量价','S':'仅原信号强度'}
SIDE = {1:'多',-1:'空',0:'合计'}


def sheet(book, name, title, note, columns, values):
    ws = book.add_worksheet(name)
    ws.hide_gridlines(2)
    ws.freeze_panes(4,2)
    ws.set_zoom(85)
    ws.set_tab_color('#105B67')
    ws.set_row(0,32)
    ws.set_row(1,30)
    ws.set_row(2,6)
    ws.set_row(3,28)
    def fmt(**kwargs):
        return book.add_format(dict(font_name='Microsoft YaHei',valign='vcenter',**kwargs))
    ws.merge_range(0,0,0,len(columns)-1,title,
                   fmt(bg_color='#143450',font_color='#FFFFFF',indent=1,bold=True,font_size=15))
    ws.merge_range(1,0,1,len(columns)-1,note,
                   fmt(bg_color='#E3F0F2',font_color='#164D59',indent=1,font_size=10))
    header = fmt(bg_color='#105B67',font_color='white',bold=True,align='center')
    styles = {}
    for i,(col,width,kind) in enumerate(columns):
        ws.set_column(i,i,width)
        ws.write(3,i,col,header)
        for j,bg in enumerate(['#FFFFFF','#F1F5FA']):
            form = {'p':'0.00%', 'v':'#,##0.00','n':'#,##0','t':'yyyy-mm-dd hh:mm',
                    'm':'0.0','b':'+0.00;[Red]-0.00;0.00'}.get(kind,'General')
            styles[i,j] = fmt(bg_color=bg,font_color='#15394D',num_format=form,align='center')
    for k,row in enumerate(values,4):
        assert len(row)==len(columns)
        ws.set_row(k,21)
        for i,value in enumerate(row):
            ws.write(k,i,value,styles[i,k%2])
    ws.autofilter(3,0,len(values)+3,len(columns)-1)
    ws.set_landscape()
    ws.fit_to_pages(1,0)
    ws.repeat_rows(0,3)


def read(file):
    return pd.read_csv(HERE/'out'/(file+'.csv'))


def create(dest):
    if dest.exists():
        raise FileExistsError(dest)
    data = read('summary')
    with xlsxwriter.Workbook(dest,{'strings_to_formulas':False,'strings_to_urls':False}) as book:
        book.set_properties({'title':'V23 启动预警复核','author':'BTC Research',
                             'created':datetime(2026,12,30)})
        rows = []
        split = pd.read_csv(HERE/'split'/'split.csv').query("bound=='lower'")
        for r in split.sort_values('side',key=lambda s:s.abs(),kind='stable').itertuples():
            a = data[(data.model==r.model)&(data.side==r.side)].set_index('lag')
            rows.append([MODELS[r.model], SIDE[r.side],r.n,r.n/24,r.hit2/r.n,r.hit5/r.n,
                         r.right,r.joint_rate,r.opportunity,r.opportunity_rate,
                         a.loc[2,'net14'],a.loc[5,'net14']])
        sheet(book,'方法对照','V23  /  提醒能否赶在行情之前  ·  币安 BTCUSDT 永续',
              '2024.12 – 2026.11 UTC  |  到达延迟 2 或 5 分钟  ·  末价对比到达后 30 分钟  ·  严格成功要求两档均提前至少 300 秒、同向先触 0.20% 且末价对',
              [('筛选方法',21,''),('方向',12,''),('提醒',12,'n'),('月均',12,'m'),
               ('2 分末价对',16,'p'),('5 分末价对',16,'p'),('严格成功数',16,'n'),
               ('严格成功率',16,'p'),('事后机会',15,'n'),('机会占比',15,'p'),
               ('2 分净 bp',15,'b'),('5 分净 bp',15,'b')],rows)
        rows = []
        for r in data.query('side==0').itertuples():
            rows.append([MODELS[r.model],r.lag,r.waves,r.caught,r.caught-r.late,r.late,
                         r.wrong,r.silent,r.first_hits,r.unique_touch,r.timeout,r.strict])
        sheet(book,'覆盖与漏报','全市场波段覆盖  /  分开统计报反和完全漏掉',
              '按独立波段首触前第 5 至 29 分钟匹配  ·  同向中晚于波段起点的单列  ·  右侧四列按提醒自身的到达价计数',
              [('筛选方法',21,''),('延迟分钟',14,'n'),('波段数',13,'n'),('同向',11,'n'),
               ('不晚于起点',16,'n'),('晚于起点',15,'n'),('报反',11,'n'),('无提醒',13,'n'),
               ('先触正确',15,'n'),('可辨首触',15,'n'),('未触',12,'n'),('单档严格',15,'n')],rows)
        monthly = read('month').query("model=='L'")
        rows = []
        for key,u in monthly.groupby('month'):
            a,b = u.sort_values('lag').itertuples()
            rows.append([key,a.n,a.longs,a.shorts,a.hits/a.n,b.hits/b.n,a.joint,
                         a.joint/a.n,a.random_joint,a.net14,b.net14])
        sheet(book,'逐月','量价与时段  /  24 个月的稳定性',
              '随机期望为从同月同侧候选抽取相同条数时的双档严格成功期望次数  ·  净均值含资金费及双边合计 14 bp 假设成本',
              [('UTC 月份',16,''),('提醒',12,'n'),('多',11,'n'),('空',11,'n'),
               ('2 分末价对',16,'p'),('5 分末价对',16,'p'),('严格成功',14,'n'),
               ('严格成功率',16,'p'),('随机期望',15,'m'),('2 分净 bp',16,'b'),('5 分净 bp',16,'b')],rows)
        q = read('calls')
        path = read('paths').set_index(['t','lag'])
        rows = []
        def result(r):
            if r.strict:
                return '成功'
            if not r.fresh:
                return '已启动或缺档'
            if r['first']<0:
                return '未触' if r['first']==-1 else '不可核验'
            if not r.touch:
                return '双触'
            if r.touch!=r.side:
                return '反向先触'
            if r.timing=='early':
                return '不足五分钟'
            if r.actual!=r.side:
                return '末价错或平'
            assert r.possible
            return '边界未明'
        for r in q.itertuples():
            a,b = path.loc[(r.t,2)],path.loc[(r.t,5)]
            rows.append([pd.Timestamp(r.t,unit='ms').to_pydatetime(), SIDE[r.side],
                         *['保留' if v else '跳过' for v in [r.L,r.V,r.S]],
                         a.entry/100,a.exit/100,result(a),b.entry/100,b.exit/100,result(b),
                         '是' if a.strict and b.strict else '否'])
        sheet(book,'全部候选','4,042 条候选  /  对照每次保留与放弃',
              '时间为五分钟收盘  ·  筛选「量价与时段」保留项查看 619 条  ·  首笔价格为 USDT  ·  双档达标仅表示历史模拟',
              [('收盘 UTC',24,'t'),('方向',11,''),('量价与时段',16,''),('仅量价',13,''),
               ('仅强度',13,''),('2 分到达',16,'v'),('30 分后',16,'v'),('2 分判定',20,''),
               ('5 分到达',16,'v'),('30 分后',16,'v'),('5 分判定',20,''),('双档达标',15,'')],rows)
    check = load_workbook(dest,read_only=True,data_only=True)
    assert [s.max_row-4 for s in check.worksheets]==[12,8,24,4042]
    rows = list(check['全部候选'].iter_rows(min_row=5,values_only=True))
    for i,total,good in [(2,619,113),(3,614,110),(4,665,85)]:
        assert sum(r[i]=='保留' for r in rows)==total
        assert sum(r[i]=='保留' and r[-1]=='是' for r in rows)==good
    check.close()


if __name__=='__main__':
    create(Path(sys.argv[1]))
