"""Build a local, filterable appendix and independently read every displayed cell back."""
from datetime import datetime
from pathlib import Path
from math import isclose
import sys
import openpyxl
import xlsxwriter
import pandas as pd
from .tables import Review,NAMES,SIDE,WIN,MODEL,A,B,C
from .base import check,dump

NAVY = "#102B43"
SEA = "#08736D"
PALE = "#EDF6F5"
FMT = {"n":"0","pct":"0.00%","delta":"+0.00%;[Red](0.00%);0.00%","txt":"General",
       "bp":"0.00;[Red](0.00);0.00","usd":"#,##0.00","avg":"0.0"}


def build(dest,report):
    review = Review()
    check(not dest.exists(),"new workbook required")
    wb = xlsxwriter.Workbook(dest,{"strings_to_formulas":False,"strings_to_urls":False})
    wb.set_properties(dict(title="BTCUSDT 永续预警模拟复核",author="BTC Research",
                      created=datetime(2026,12,28),comments="RG20 / RG20B"))
    def format_cell(**items):
        return wb.add_format(dict(font_name="Microsoft YaHei",font_size=10,valign="vcenter",**items))
    title = wb.add_format(dict(font_name="Microsoft YaHei",font_size=15,bold=True,indent=1,
                          font_color="#FFFFFF",bg_color=NAVY,valign="vcenter"))
    note = format_cell(font_color=NAVY,bg_color=PALE,text_wrap=True,indent=1)
    headings = format_cell(font_color="#FFFFFF",bg_color=SEA,bold=True,text_wrap=True,align="center")
    styles = {(kind,i):format_cell(font_color=NAVY,num_format=fmt,align="left" if kind=="txt" else "right",
               bg_color=["#FFFFFF","#F1F5F8"][i],indent=1) for i in range(2) for kind,fmt in FMT.items()}
    pages = {}
    def sheet(name,heading,hint,columns,rows,freeze=2):
        page = wb.add_worksheet(name)
        page.hide_gridlines(2)
        page.set_zoom(90)
        page.set_tab_color(SEA if len(pages)%2==0 else NAVY)
        page.set_landscape()
        page.fit_to_pages(1,0)
        page.repeat_rows(0,2)
        page.set_row(0,34)
        page.set_row(1,45)
        page.set_row(2,36)
        page.freeze_panes(3,freeze)
        page.merge_range(0,0,0,len(columns)-1,heading,title)
        page.merge_range(1,0,1,len(columns)-1,hint,note)
        for i,(label,width,_) in enumerate(columns):
            page.set_column(i,i,width)
            page.write(2,i,label,headings)
        values = []
        for j,line in enumerate(rows,3):
            page.set_row(j,21)
            out = []
            for k,(value,(_,_,kind)) in enumerate(zip(line,columns,strict=True)):
                val = None if pd.isna(value) else str(value) if kind=="txt" else float(value)
                page.write(j,k,val,styles[kind,j%2])
                out.append(val)
            values.append(out)
        check(len(values)>0,name)
        page.autofilter(2,0,len(values)+2,len(columns)-1)
        pages[name] = [heading,hint,[c[0] for c in columns],values]
    def count(*labels):
        return [(x,13,"n") for x in labels]
    def txt(*labels):
        return [(x,15,"txt") for x in labels]
    def pct(*labels):
        return [(x,14,"pct") for x in labels]
    def bp(*labels):
        return [(x,15,"bp") for x in labels]
    start = txt("区间","方案")
    main = []
    for tag,name in WIN.items():
        for c,label in NAMES.items():
            a,b = [review.point(tag,c,l) for l in (180,360)]
            z = review.robust.loc[tag,c,"all"]
            u = review.limit.loc[tag,c]
            main.append([name,label,a.n,a.n/(18 if tag=="primary" else 6),a.accuracy,b.accuracy,
                         a.right,b.right,z.right_ends,z.right_all,z.early_ends,
                         u.upper_any,a.net_bp,b.net_bp])
    sheet("摘要","BTCUSDT 永续   /   方向准确率与送达时间",
          "主窗为 2024 年 12 月到 2026 年 5 月，近期为随后 6 个月。快慢档从触发分钟起算 3、6 分钟。K 和 X 是同一批时点。每端按 7 基点及资金费计算，模拟观察期为 30 分钟。",
          start+count("提醒数")+[("月均",13,"avg")]+pct("快档正确率","慢档正确率")+
          count("快档正确","慢档正确","两档均对","181 档均对","两档均严格提前")+
          pct("只删不改上限")+bp("快档净基点","慢档净基点"),main)
    detail_cols = start+[("触发分钟 UTC",23,"txt"),("方向",10,"txt"),("最早判断时间 北京",25,"txt"),
                         ("逆15分",12,"txt")]
    for tag in ("快","慢"):
        detail_cols += [(tag+"档首价",16,"usd"),(tag+"档终价",16,"usd")]+\
                       txt(tag+"档终点",tag+"档首触",tag+"档严格提前")+bp(tag+"档净基点")
    detail_cols += count("首触对的时刻数","终点对的时刻数","严格提前时刻数","触发相隔分钟")
    sheet("逐条","逐条复核   /   用 UTC 触发分钟对齐原记录",
          "3、6 分钟两档均以十秒内首笔公开成交取价。首触看 0.2% 对称幅度。时刻数最多 181，每条只算一次提醒。相隔分钟是两个触发条件之间的距离。北京列为模拟判断时间。",
          detail_cols,review.details(),3)
    ledger = pd.read_csv(A/"ledger.csv.gz")
    subset = ledger[(ledger.clock=="K")&ledger.method.isin(["O","X"])&ledger.lag.isin([180,360])]
    by_time = subset.set_index(["t","method","lag"]).sort_index()
    together = []
    for t in sorted(subset.t.unique()):
        old = by_time.loc[(t,"O",180)]
        new = by_time.loc[(t,"X",180)]
        values = [WIN[old.window],pd.Timestamp(t,unit="ms").strftime("%Y-%m-%d %H:%M"),
                  "多" if old.d>0 else "空","多" if new.d>0 else "空","是" if old.d!=new.d else "否"]
        for d in (180,360):
            left = by_time.loc[(t,"O",d)]
            right = by_time.loc[(t,"X",d)]
            check(left.truth==right.truth,"same-price reference")
            actual = {1:"涨",0:"平或无价",-1:"跌"}[left.truth]
            gain = "均对" if left.right and right.right else "改对" if right.right else "改错" if left.right else "均未对"
            values.extend([actual,gain,left.net_bp,right.net_bp])
        together.append(values)
    sheet("同刻对比","原判断与新判断并排核对   /   同一提醒只算一次",
          "筛选“改向”可直接查看逐条改对和改错的记录。实际涨跌来自相同收取时刻和相同的半小时终点。",
          txt("区间")+[("触发分钟 UTC",23,"txt")]+txt("原方向","新方向","改向")+
          txt("快档实际","快档结果")+bp("原快净基点","新快净基点")+
          txt("慢档实际","慢档结果")+bp("原慢净基点","新慢净基点"),together,2)
    prior = pd.read_csv(B/"prior_moves.csv")
    sheet("判断前状态","先检查判断时是否已有明显位移",
          "L 从最后盘整收盘价起算，R 从笔数翻倍前一根收盘价起算，K 从触发前收起算。已动均指任一侧触及 0.2%。后两列为追加诊断，不用于删选。",
          start+count("收取秒","提醒数","判断时已动","触发至收取已动","仅更早已动","任一已动","严格提前","更早已动仍计提前","两段均清晰且提前"),
          ([WIN[r.window],NAMES[r.clock],r.lag,r.n,r.at_decision,r.pre_move,r.before_only,r.any_prior,
            r.early,r.early_with_prior,r.early_clear] for r in prior.itertuples()))
    sheet("每月","按 UTC 自然月复核   /   零提醒月份也保留",
          "月均用完整窗口计算。未对含终点平价和缺价。多空分母按模型当时发出的方向划分。",
          txt("月份","区间","方案")+count("提醒数","多向","空向","快档正确","慢档正确")+
          pct("快档正确率","慢档正确率")+count("多快对","多慢对","空快对","空慢对","两档均对","两档均提前","实际涨跌冲突"),
          ([r.month,WIN[r.window],NAMES[r.arm],r.n,r.longs,r.shorts,r.right_180,r.right_360,
            r.right_180/r.n if r.n else None,r.right_360/r.n if r.n else None,
            r.long_ok_180,r.long_ok_360,r.short_ok_180,r.short_ok_360,r.both_right,r.both_early,r.conflict]
           for r in review.month.itertuples()),3)
    sheet("多空与成本","各档送达与取价敏感性   /   每笔名义变动",
          "首笔为共同参考价。主动侧按看多买入卖出、看空卖出买入的主动方向取价。均值只用有价格记录，平价和缺价仍计入方向分母。正值数按基点扣费后统计。",
          start+txt("取价","判向")+count("收取秒","提醒数","正确数","平价","缺价")+pct("正确率")+
          count("可计费","跨资金费","净正数","压力净正数","已先越线","严格提前","资料标记")+
          bp("毛基点","资金费基点","净基点","压力净基点","整点资金费净基点"),
          ([WIN[r.window],NAMES[r.arm],"首笔" if r.mode=="first" else "主动侧",SIDE[r.group],r.lag,r.n,
            r.right,r.flat,r.missing,r.accuracy,r.priced,r.funded,r.positive,r.stress_positive,r.pre_move,
            r.early,r.flag,r.gross_bp,r.funding_bp,r.net_bp,r.stress_bp,r.boundary_net_bp]
           for r in review.summary.itertuples()))
    stable = []
    for (tag,c,s),r in review.robust.iterrows():
        stable.append([WIN[tag],NAMES[c],SIDE[s],r.n]+
                      [r[k+"_"+v] for k in ["first","right","early","positive","stress_positive"]
                       for v in ["ends","all","unstable","none"]])
    sheet("延时稳定性","相同提醒   /   两端对不代表中间都对",
          "从 T+180 秒到 T+360 秒逐秒收取。两端指 180、360 秒。中间失效仅计两端都对但中途未通过的提醒。净正、压力净正按每端 7、15 基点。",
          start+txt("判向")+count("提醒数")+count(*(k+" · "+v for k in
          ["先对","终点对","严格提前","净正","压力净正"] for v in ["两端","全程","中间失效","全未过"])),stable)
    sheet("逐秒","逐秒核查   /   送达时刻对同一批提醒的影响",
          "等待秒数从模拟判断完成时刻算起。X 在 T+90 秒，其他在 T+60 秒。双触、未触、无价均不计为先对。不可挑选最好的一秒当成新参数。",
          start+txt("判向")+count("收取秒","等待秒","提醒数","先对","先反","同秒双触","未触","无首价",
          "终点对","已启动","严格提前","净正数","压力净正数")+bp("净基点","压力净基点"),
          ([WIN[r.window],NAMES[r.method],SIDE[r.group],r.lag,r.wait,r.n,r.first,r.first_wrong,
            r.tie,r.no_touch,r.no_entry,r.right,r.pre_move,r.early,r.positive,r.stress_positive,r.net_bp,
            r.stress_bp] for r in review.trace.itertuples()))
    sheet("独立波段","从市场波段查漏报   /   分母与提醒数不同",
          "独立市场波段的首触前 5 至 30 分钟需已收到提醒。按首触分钟的第 0 秒和第 59 秒分别核对。新增和丢失均相对 K 的同向捕捉。漏报包括没有提醒和方向相反。",
          start+txt("波段方向")+count("收取秒","首触秒偏移","波段数","方向同","方向反","无提醒","漏报","新增同向","丢失同向")+
          pct("同向覆盖率"),([WIN[r.window],NAMES[r.arm],SIDE[r.group],r.lag,r.edge,r.total,r.aligned,
            r.opposite,r.absent,r.missed,r.found,r.lost,r.recall] for r in review.wave.itertuples()))
    limits = []
    for (w,c),r in review.limit.iterrows():
        limits.append([WIN[w],NAMES[c],r.n,r.min_required,r.both_right,r.fast_only,r.slow_only,r.neither,
                       r.conflicts,r.unresolved,r.upper_any,r.max_size_at_70])
    sheet("只删不改","只删提醒，不改方向   /   事后可达上限",
          "假设已知道全部未来，无限制地删减，但至少保留月均 20 条。上限是两档中较低正确率可达到的最大值。最后一列放开频率限制后反算，不代表实际能事先选出。",
          start+count("提醒数","需保留","两档均对","仅快档对","仅慢档对","均未对","涨跌冲突","任一平缺")+
          pct("准确率上限")+count("双档70%最多留"),limits)
    controls = []
    for file,clock in [(A/"summary.csv",["K"]),(C/"summary.csv",["L","R"])]:
        t = pd.read_csv(file)
        h = t[(t["mode"]=="first")&(t.group=="all")&t.lag.isin([180,360])&t.clock.isin(clock)]
        for r in h.itertuples():
            controls.append([WIN[r.window],NAMES[r.clock],MODEL[r.method],r.lag,r.n,r.right,r.accuracy,
                             r.early,r.longs,r.shorts,r.zero,r.net_bp])
    sheet("基线","相同名单上的方向对照   /   每个方法保留原时点",
          "K 另列缩短观测、打乱顺序、仅顺序、同向才发。仅同向才发按发出数作分母。其他对照零判向计未对。",
          start+[("方法",21,"txt")]+count("收取秒","分母","正确数")+pct("正确率")+
          count("严格提前","看多","看空","零判向")+bp("净基点"),controls)
    changes = pd.read_csv(A/"corrections.csv")
    changes = changes[(changes.clock=="K")&(changes.method=="X")&(changes.group=="all")]
    sheet("改向得失","X 相对同批方法   /   把改判与额外等待分开",
          "收取秒数相同才是同价改判。X 的 210、390 秒分别与原方法的 180、360 秒匹配决策后的等待时间，起终价格会改变。",
          txt("区间")+[("对照",19,"txt")]+count("X 收取秒","对照收取秒","分母","改向","改对","改错","净增正确","均未对","涨跌标签变动","净增严格提前"),
          ([WIN[r.window],MODEL[r.reference],r.lag,r.ref_lag,r.n,r.changed,r.gain,r.loss,r.net_right,
            r.neither,r.sign_shift,r.net_early] for r in changes.itertuples()))
    metric = dict(right_180="快档正确率",right_360="慢档正确率",both_early="两档均严格提前")
    sheet("区间","月度配对重抽   /   主窗比较",
          "20,000 次自然月有放回重抽。每次重选最强简单基线。X 按九项、L 按五项分别校正。区间反映历史月份波动，无法消除重复研究的选择偏差。",
          [("检验",16,"txt"),("指标",21,"txt"),("对照",20,"txt"),("比较次数",14,"n")]+
          [(k,16,"delta") for k in ("正确率差","区间下界","区间上界")],
          ([NAMES[r.arm],metric[r.metric],MODEL[r.reference],9 if r.arm=="X" else 5,
            r.difference,r.lower,r.upper] for r in review.ci.itertuples()))
    wb.close()
    checkbook = openpyxl.load_workbook(dest,read_only=True,data_only=False)
    check(checkbook.sheetnames==list(pages),"workbook order")
    cells = 0
    for name,(heading,hint,cols,lines) in pages.items():
        actual = checkbook[name].iter_rows()
        check(next(actual)[0].value==heading and next(actual)[0].value==hint,"titles")
        check([v.value for v in next(actual)]==cols,"labels")
        for values,stored in zip(lines,actual,strict=True):
            for item,cell in zip(values,stored,strict=True):
                match = (isclose(cell.value,item,rel_tol=1e-12,abs_tol=1e-11)
                         if isinstance(item,float) else item==cell.value)
                check(cell.data_type!="f" and match,(name,cell.value,item))
                cells += 1
    checkbook.close()
    proof = dict(sheet_count=len(pages),compared_cells=cells,
                 rows=[len(data[-1]) for data in pages.values()],mismatches=0)
    dump(proof,report)
    print(proof)


if __name__=="__main__":
    build(*map(Path,sys.argv[1:]))
