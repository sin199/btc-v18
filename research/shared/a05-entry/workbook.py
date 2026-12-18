"""Make a macro-free mobile workbook with cached results for read-only viewers."""
from datetime import datetime
from pathlib import Path
import argparse
import pandas as pd
import xlsxwriter
from openpyxl import load_workbook
from boundary import quote

HERE = Path(__file__).resolve().parent


def create(output):
    rows = pd.read_csv(HERE/"results/calls.csv").query("phase=='main'")
    samples = rows.groupby(["venue","s"]).head(1).sort_values(["venue","s"],ascending=[True,False])
    book = xlsxwriter.Workbook(str(output))
    book.set_properties({"title":"A05 多空入场价试算", "created":datetime(2026,12,18)})
    def fmt(bg, color, align="left", num=None, bold=False, size=11):
        options = dict(font_name="Microsoft YaHei", font_size=size, align=align, valign="vcenter",
                       bg_color=bg, font_color=color, bold=bold, indent=int(align!="center"))
        if num:
            options["num_format"] = num
        return book.add_format(options)
    money = '#,##0.00'
    signed = '+0.00;-0.00;0.00'
    title = fmt("#173349","white",bold=True,size=14)
    caption = fmt("#E9EFF4","#374C5D",size=10)
    label = fmt("#F4F7FA","#25435A")
    hint = fmt("#FFFFFF","#455E70",size=10)
    note = fmt("#FFF0DA","#895514",size=10)
    result = fmt("#163A50","#BDF3E9","right",money,True,14)
    head = fmt("#DCE6ED","#233E53","center",bold=True)
    pformat = fmt("#E7EFF5","#264557","center",'0.00"%"')
    col = fmt("#E7EFF5","#264557","center",money)
    cell = fmt("#F1F4F7","#214153","center",signed)
    pos = book.add_format(dict(bg_color="#D8F3EC",font_color="#135F4B"))
    neg = book.add_format(dict(bg_color="#FCE7DF",font_color="#853D23"))
    expected = {}
    for row in samples.itertuples():
        side = row.s
        market = "币安" if row.venue=="bn" else "OKX"
        name = market+("多" if side==1 else "空")
        sh = book.add_worksheet(name)
        sh.hide_gridlines(2)
        sh.set_column("A:D",14.7)
        sh.set_default_row(25)
        sh.set_row(0,36)
        sh.set_tab_color("#168677" if side==1 else "#C56C45")
        sh.freeze_panes(2,0)
        sh.fit_to_pages(1,1)
        sh.set_margins(.25,.25,.35,.35)
        def line(n, text, style=hint):
            sh.merge_range(f"A{n}:D{n}", text, style)
        stamp = pd.Timestamp(row.decision_ms,unit="ms",tz="UTC").tz_convert("Asia/Shanghai")
        line(1, "A05    "+name+"   /   BTC 永续保本试算", title)
        line(2, f"历史样例   {stamp:%Y-%m-%d %H:%M}   北京时间", caption)
        line(3, "修改浅蓝色数值。切换底部工作表可换方向和交易所。")
        fields = ["入场参考价 · USDT","有利退出价","不利退出价","有利概率 · %","单边手续费 · bp","单边滑点 · bp"]
        q,g,b,p,fee,h = row.c1,round(row.Response_favorable,2),round(row.Response_unfavorable,2),round(row.Response_p*100,4),5,2
        vals = [q,g,b,p,fee,h]
        for n,(field,value) in enumerate(zip(fields,vals),4):
            sh.merge_range(f"A{n}:B{n}",field,label)
            form = fmt("#E1F0FF","#125184","right",'0.0000' if n==7 else money,True)
            sh.merge_range(f"C{n}:D{n}",value,form)
            sh.data_validation(f"C{n}",dict(validate="decimal", criteria="between",
                minimum=.0000001 if n<7 else 0, maximum=1e9 if n<7 else 100 if n==7 else 9999.9999,
                ignore_blank=False, error_title="检查数值",error_message="请输入范围内的数字。"))
        line(10,"做多时有利退出价须更高。" if side==1 else "做空时有利退出价须更低。",note)
        # Hidden algebra is fixed independently of the six editable cells.
        sh.set_column("F:F",13,None,{"hidden":True})
        sh.write_number("F1",side)
        valid = "AND(COUNT(C4:C9)=6,MIN(C4:C6)>0,MAX(C4:C6)<=1000000000,F1*(C5-C6)>0,C7>=0,C7<=100,MIN(C8:C9)>=0,MAX(C8:C9)<10000)"
        sh.write_formula("F2","=IFERROR("+valid+",FALSE())",None,True)
        sh.write_formula("F3","=(F1-C8/10000)*(1-F1*C9/10000)",None,(side-fee/1e4)*(1-side*h/1e4))
        sh.write_formula("F4","=(F1+C8/10000)*(1+F1*C9/10000)",None,(side+fee/1e4)*(1+side*h/1e4))
        data = quote(side,q,g,b,p/100)
        lines = [("做多保本上限" if side==1 else "做空保本下限",
                  "F3*(C5*C7/100+C6*(1-C7/100))/F4",data["bound"],result),
                 ("余量 · USDT","F1*(C11-C4)",data["gap"],fmt("#EAF3F1","#145947","right",signed)),
                 ("保本所需概率","(F4*C4/F3-C6)/(C5-C6)",data["p_required"],fmt("#EAF3F1","#145947","right","0.00%")),
                 ("预期净变动 · bp","10000*(F3*(C5*C7/100+C6*(1-C7/100))/C4-F4)",data["expected_bp"],
                  fmt("#EAF3F1","#145947","right",signed))]
        for n,(field,formula,value,form) in enumerate(lines,11):
            sh.merge_range(f"A{n}:B{n}",field,label)
            sh.merge_range(f"C{n}:D{n}","",form)
            sh.write_formula(f"C{n}",'=IF($F$2,'+formula+',"检查输入")',form,value)
        line(15,"余量为负即超出界限。保本概率高于 100% 表示无解。")
        line(16,"价格和概率敏感性   /   预期净变动 · bp",title)
        sh.write("A17","入场价",head)
        for colid,delta in zip("BCD",(-5,0,5)):
            sh.write_formula(colid+"17",f'=IF($F$2,$C$7+({delta}),"")',pformat,p+delta)
        for n,mult in enumerate([.999,1,1.001],18):
            sh.write_formula(f"A{n}",f'=IF($F$2,$C$4*{mult},"")',col,q*mult)
            for colid,delta in zip("BCD",(-5,0,5)):
                prob = colid+"$17"
                formula = f'=IF(AND($F$2,{prob}>=0,{prob}<=100),10000*($F$3*($C$5*{prob}/100+$C$6*(1-{prob}/100))/$A{n}-$F$4),"")'
                value = quote(side,q*mult,g,b,(p+delta)/100)["expected_bp"]
                sh.write_formula(colid+str(n),formula,cell,value)
        for op,style in [(">",pos),("<",neg)]:
            sh.conditional_format("B18:D20",dict(type="cell",criteria=op,value=0,format=style))
        line(21,"每行入场价变动 0.1%，每列有利概率变动 5 个百分点。")
        line(22,"有利概率是情景假设，不能用作真实胜率。",note)
        line(23,"含手续费和滑点，不含资金费与市场冲击。1 bp = 0.01%。")
        line(24,"只作离线研究，不接实时行情，不下单。")
        sh.print_area("A1:D24")
        expected[name]=row.Response_bound
    book.close()
    view = load_workbook(output,data_only=True)
    raw = load_workbook(output)
    assert len(view.worksheets)==4
    for name, bound in expected.items():
        assert abs(view[name]["C11"].value-bound)<.02
        assert abs(view[name]["C19"].value-view[name]["C14"].value)<1e-8
        assert raw[name]["C11"].data_type=="f" and raw[name]["B18"].data_type=="f"
    print("PASS four archival examples, cached boundaries and formula cells")


if __name__=="__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--output",type=Path,required=True)
    create(parser.parse_args().output)
