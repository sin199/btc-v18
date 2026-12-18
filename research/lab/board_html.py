"""Read-only static research dashboard. Does not fetch or submit anything."""
import argparse,html
from pathlib import Path
from core import *
from leaderboard import board,load_result
def main():
    p=argparse.ArgumentParser();p.add_argument('output',type=Path);p.add_argument('results',type=Path,nargs='+');a=p.parse_args()
    groups=board([load_result(x) for x in a.results]);e=html.escape
    css='''*{box-sizing:border-box}body{margin:0;background:#f5f7fa;color:#182334;font:15px/1.55 system-ui,sans-serif}main{max-width:1160px;margin:auto;padding:28px 22px}h1{margin:0;font-size:30px}h2{font-size:18px}p{color:#56677a}section{background:white;border:1px solid #dce3eb;border-radius:12px;margin:20px 0;padding:18px}.tag{font-size:12px;padding:4px 8px;background:#f0f4f9;border-radius:5px}table{border-collapse:collapse;width:100%;font-variant-numeric:tabular-nums}th,td{text-align:right;padding:12px 8px;border-bottom:1px solid #e5eaf0;white-space:nowrap}th{font-size:12px;color:#5b6877}td:first-child,th:first-child{text-align:left}td:nth-child(2),th:nth-child(2){text-align:left}small{display:block;color:#657488}.pos{color:#176a66}.neg{color:#a23e38}.table{overflow:auto}.note{font-size:13px}details{margin-top:12px}summary{cursor:pointer;font-weight:600}footer{font-size:12px;color:#607080}'''
    out=['<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>BTC Lab · 研究排行榜</title><style>'+css+'</style><main><h1>BTC Lab · 研究排行榜</h1><p>同一数据快照、时段与评价口径内比较。历史回放不参与正式样本外排名；数值为模拟研究，不是账户收益。</p>']
    def fmt(x,p=4):return '—' if x is None else f'{x:.{p}f}'
    for g,rr in groups.items():
        out.append('<section><h2>评价组 <span class="tag">'+e(g[:12])+'</span></h2><div class="table"><table><thead><tr><th>模型 / 参与者</th><th>状态</th><th>正式名次</th><th>双所平均 F1</th><th>平均净变化 bp</th></tr></thead><tbody>')
        for r in rr:
            n=r['net_macro'];out.append(f'<tr><td>{e(r["model"])}<small>{e(r["participant"])} · {e(r["experiment"])}</small></td><td>{e(r["status"])}</td><td>{r["rank"] or "—"}</td><td>{fmt(r["f1_macro"])}</td><td class="{"neg" if n is not None and n<0 else "pos"}">{fmt(n,2)}</td></tr>')
        out.append('</tbody></table></div>')
        for r in rr:
            out.append(f'<details><summary>{e(r["model"])} · 各交易所明细</summary><div class="table"><table><thead><tr><th>交易所</th><th>提醒</th><th>事件</th><th>命中</th><th>F1</th><th>净 bp</th><th>可用率</th></tr></thead><tbody>')
            for k,v in r['venues'].items():
                m=v['metrics'];q=v['quality'];out.append(f'<tr><td>{e(k)}</td><td>{m["alerts"]}</td><td>{m["events"]}</td><td>{m["hits"]}</td><td>{fmt(m["f1"])}</td><td>{fmt(m["net_bp"],2)}</td><td>{q["coverage"]:.2%}</td></tr>')
            out.append('</tbody></table></div></details>')
        out.append('</section>')
    out.append('<footer>排名仅用于研究筛选，不表示统计显著性。跨所相关，不能当作独立样本。</footer></main></html>')
    new(a.output,''.join(out).encode())
if __name__=='__main__':main()
