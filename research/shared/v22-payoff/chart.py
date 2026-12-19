"""Optional reproducible fold-level plot; read only the locked attribution table."""
import csv
from pathlib import Path
import sys
from PIL import Image, ImageDraw, ImageFont


def chart(source,target):
    with source.open() as f:
        rows = list(csv.DictReader(f))
    image = Image.new("RGB",(1380,665),"white")
    draw = ImageDraw.Draw(image)
    ink,grey,teal,rust = "#153753","#506884","#007A75","#B14427"
    def label(x,y,t,size=19,color=ink,align="mm",bold=False):
        style = "Bold" if bold else "Regular"
        font = ImageFont.truetype(f"/usr/share/fonts/opentype/noto/NotoSansCJK-{style}.ttc",size,index=2)
        draw.text((x,y),str(t),font=font,fill=color,anchor=align)
    label(42,43,"V22-08    允许观望后，每笔模拟净收益随时间变化",34,ink,"lm",True)
    label(43,94,"每列为连续 28 天，按判断日期分组。已扣双边费用与滑点，只统计实际参与的机会。",20,grey,"lm")
    for left,txt in ((98,"A   2021 年 1 月 1 日起，82 次参与"),(734,"B   2021 年 6 月 18 日起，43 次参与")):
        draw.rounded_rectangle([left,131,left+596,175],radius=5,fill="#EEF3F8")
        label(left+298,153,txt,21,ink,"mm",True)
    for v in (60,40,20,0,-20,-40):
        y = 390-2.45*v
        label(79,y,v,17,grey,"rm")
        for left in (98,734):
            draw.line((left,y,left+596,y),fill="#9BAEC1" if v==0 else "#E3EAF1",width=2)
    label(54,199,"bp",16,grey)
    for i,r in enumerate(rows):
        val = float(r["net_bp"])
        x = (98 if i<6 else 734)+48+i%6*100
        y = 390-val*2.45
        color = teal if val>=0 else rust
        draw.rectangle([x-28,min(y,390),x+28,max(y,390)],fill=color)
        label(x,y+(-17 if val>=0 else 17),f"{val:+.1f}",18,color,"mm",True)
        label(x,560,r["start"][5:].replace("-","/"),18)
        label(x,594,r["n"],20,ink,"mm",True)
    label(79,560,"首日",16,grey,"rm")
    label(79,594,"笔数",16,grey,"rm")
    label(43,637,"1 bp = 0.01%     ·     样本量见图下方。末两列只有 1 笔和 2 笔，不能与大样本等量解读。",17,grey,"lm")
    assert not target.exists()
    image.save(target)


if __name__=="__main__":
    chart(*map(Path,sys.argv[1:]))
