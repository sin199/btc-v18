"""Render A06's two denominators and directional split from the archived CSV."""
import csv
from pathlib import Path
from PIL import Image, ImageFont, ImageDraw

HOME = Path(__file__).resolve().parent
FONTS = Path("/usr/share/fonts/opentype/noto")
ink, note, blue, copper = "#102C43", "#445F72", "#006D75", "#AE482E"
paper, light, line = "#F8F7F2", "#E1E8E7", "#CBD6D8"
canvas = Image.new("RGB", (1200, 1610), paper)
draw = ImageDraw.Draw(canvas)


def text(x, y, s, size=32, color=ink, bold=False, right=False):
    face = "Bold" if bold else "Regular"
    font = ImageFont.truetype(str(FONTS/("NotoSansCJK-"+face+".ttc")), size, index=2)
    anchor = "rm" if right else "lm"
    left, _, end, _ = draw.textbbox((x,y),s,font=font,anchor=anchor)
    assert 0 <= left < end <= 1200, s
    draw.text((x,y), s, font=font, anchor=anchor, fill=color)


def panel(records, key, y, title, label, color):
    text(65,y,title,43,ink,True)
    text(65,y+63,label,32,note)
    for offset, (venue, g) in enumerate(records.items()):
        m = y+151+offset*79
        value = float(g[key])
        n, h = int(g["flagged" if key=="precision" else "moved"]), int(g["hits"])
        assert abs(value-h/n)<1e-9
        text(65,m,venue,35,ink,True)
        draw.rectangle((190,m-15,765,m+15),light)
        draw.rectangle((190,m-15,190+round(value*575),m+15),color)
        text(945,m,f"{h}/{n}",32,note,right=True)
        text(1135,m,f"{value:.1%}",42,color,True,True)


with (HOME/"volatility/summary.csv").open() as f:
    data = {("币安" if row["venue"]=="bn" else "OKX"): row for row in csv.DictReader(f)
            if row["phase"]=="main" and row["model"]=="Vol"}
assert list(data)==["币安","OKX"]
draw.rectangle((0,0,1199,304),ink)
text(65,62,"BTC 永续    /    A06     •     历史研究",30,"#8EDED0",True)
text(1135,62,"2026.09.17 – 12.15   UTC",27,"#CFDDE5",right=True)
text(65,155,"波动能分层，方向仍难判断",67,"#FFFFFF",True)
text(65,246,"仅看过去 1 小时和 24 小时波动率，预测随后是否走出 0.50%。",32,"#E3ECF1")
panel(data,"precision",375,"01    标出后，多少次真的动了？","分母为模型标出的机会。向任一侧走到 0.50% 都算。",blue)
draw.line((65,675,1135,675),line,2)
panel(data,"recall",734,"02    实际发生的波动，模型抓到了多少？","分母为启动样本中实际走到 0.50% 的事件。约七成被漏掉。",ink)
draw.line((65,1034,1135,1034),line,2)
text(65,1095,"03    标出且发生的波动，先往哪边走？",43,ink,True)
for offset,(venue,g) in enumerate(data.items()):
    y = 1203+offset*84
    a,b = int(g["continuation"]), int(g["reversal"])
    assert a+b == int(g["hits"])
    text(65,y,venue,35,ink,True)
    mid = 190+round(945*a/(a+b))
    draw.rectangle((190,y-31,mid-2,y+31),blue)
    draw.rectangle((mid+2,y-31,1135,y+31),copper)
    text(225,y,f"延续  {a} 次",33,"white",True)
    text(1100,y,f"反转  {b} 次",33,"white",True,True)
draw.rectangle((0,1371,1199,1609),"#E5ECEB")
text(65,1426,"口径    15 分钟涨跌达到 0.25% 后，等 10 分钟再计入后续 50 分钟。",30,ink)
text(65,1481,"只按五分钟收盘判定。预测波动概率 ≥ 50% 时标出。",30,ink)
text(65,1548,"事后探索  /  两所样本重叠  /  波动发生率不能当成多空胜率",31,blue,True)
canvas.save(HOME/"A06.png")
