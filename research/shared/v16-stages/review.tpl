<!doctype html><html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<meta name="color-scheme" content="dark">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; img-src data:">
<title>BTCUSDT · V16 趋势回放</title>
<style>
*{box-sizing:border-box}
body{margin:0;background:#0a1019;color:#f3f7ff;font:15px/1.5 -apple-system,BlinkMacSystemFont,'PingFang SC','Noto Sans CJK SC',system-ui,sans-serif;font-variant-numeric:tabular-nums}
main{max-width:530px;padding:0 16px 30px;margin:auto}
header,.line,.times,.jumps,.steps,.official,footer,.pair{display:flex;justify-content:space-between;align-items:center;gap:8px}
header{padding:21px 1px 17px}h1{font:700 20px/1 system-ui,sans-serif;letter-spacing:-.4px;margin:0}
.coin{display:grid;place-items:center;width:30px;height:30px;background:#ffa936;color:#101b28;border-radius:50%;font:700 23px/1 sans-serif;transform:rotate(11deg)}
.version{font-size:12px;color:#ffd283;background:#342c21;border-radius:6px;padding:3px 7px;font-weight:600}
.replay,.muted,.times,footer,.dateline,.explain,.line{font-size:12px;color:#a8b9d1}
.replay{display:flex;align-items:center;gap:6px;color:#c6d6ee}
.replay svg{width:16px;height:16px}
.card{border:1px solid #27374b;border-radius:19px;background:linear-gradient(135deg,#19273a,#121c2b 80%);padding:17px}
.grid,.col{display:grid;gap:13px;min-width:0}
.col{align-content:start}
.price{color:#f5f8ff;font:650 32px/1.3 system-ui,sans-serif;letter-spacing:-1px}
.price small{font-size:14px;color:#afc1d6;font-weight:500;letter-spacing:0}
.chart{width:100%;height:86px;display:block;margin:5px 0 0;overflow:visible}
.dateline{font-size:13px;margin-bottom:4px}
#change{font-weight:600;font-size:14px}
.times{font-size:11px;margin-top:2px;letter-spacing:.01em}
button,summary,input{font:inherit;cursor:pointer;touch-action:manipulation}
button{color:#c9d8ea;border:1px solid #30445d;border-radius:9px;text-align:center;background:#192739;font-size:13px;min-height:38px;padding:6px 10px;white-space:nowrap}
button:disabled{opacity:.38;cursor:default}
button:hover:enabled{background:#263a52}
button:focus-visible,summary:focus-visible,input:focus-visible{outline:2px solid #80bcff;outline-offset:3px}
button[aria-pressed=true]{color:#dbedff;background:#244262;border-color:#5480ae}
.jumps{gap:6px;display:grid;grid-template-columns:repeat(4,minmax(0,1fr))}
.jumps button{font-size:13px;line-height:1.6;padding:6px 0}
.jumps small{font-size:11px;display:block;color:#abc2de}
.steps{margin:13px 0 11px;gap:10px}
.steps button{font-size:19px;flex:none;line-height:1;padding:0;width:38px}
input{min-width:0;flex:1;width:100%;accent-color:#86b8f4;margin:0;height:32px}
.official{padding:15px 16px;gap:12px;justify-content:flex-start;background:#141e2c}
.official b{flex:none;font-size:23px;padding-right:16px;border-right:1px solid #304156;letter-spacing:.08em}
.official .muted{font-size:12px;margin-bottom:2px}
#reason{font-size:14px}
.vs-panel.card{padding:18px 17px;background:linear-gradient(155deg,#1b2d43 0%,#141f2f 50%,#121c2b 100%)}
.explain{padding:5px 3px;line-height:1.85;font-size:13px}
.explain b{display:block;color:#cbd9eb;font-size:14px;margin-bottom:4px}
footer{margin:19px 0 0;padding-top:12px;border-top:1px solid #223046;gap:4px;flex-wrap:wrap;font-size:11px}
@media(min-width:855px){
  main{max-width:960px;padding:0 30px 30px}header{padding:34px 0 24px}
  .grid{grid-template-columns:1fr 1fr;gap:20px;align-items:start}.col{gap:18px}
  .card,.vs-panel.card{padding:21px}.chart{height:136px}
  .price{font-size:39px}.explain{font-size:14px}.vs-panel .vs-intro{font-size:15px}
  .jumps button{font-size:14px;padding:8px 4px}.steps{margin:17px 0 14px}
}
@media(max-width:360px){main{padding:0 10px 20px}.card,.vs-panel.card{padding:13px}.price{font-size:27px}header{padding:16px 0 13px}h1{font-size:18px}.pair{gap:6px}.jumps small{font-size:10px}.chart{height:68px}.official b{font-size:20px;padding-right:10px}}
#after{border-radius:14px;background:#121d2c;border:1px solid #27374b;font-size:13px;color:#b7c9e0;overflow:hidden}
#after summary{list-style:none;display:flex;align-items:center;justify-content:space-between;gap:5px;padding:13px 16px}
#after summary::-webkit-details-marker{display:none}
#after summary:after{content:'＋';font-size:16px}
#after[open] summary:after{content:'−'}
#after b{font-size:14px;color:#e6effc;margin-right:4px}
#outcomes{padding:0 16px 14px;line-height:1.8;color:#acc0da}
#outcomes .score{display:grid;grid-template-columns:1fr 1.1fr 1fr auto;gap:5px;border-top:1px solid #293c54;padding:7px 0;font-size:13px}
#outcomes .score span:nth-child(n+2){text-align:right}
#outcomes .score:last-of-type{margin-bottom:5px}
#outcomes p{margin:0 0 8px}
#outcomes small{font-size:12px;color:#a5b7cd}
@media(max-width:854px){.col{display:contents}.grid{grid-template-columns:minmax(0,1fr)}#after{grid-row:4}.explain{grid-row:5}}
/*PANEL*/
</style></head>
<body><main>
<header><div class="pair"><span class="coin">₿</span><h1>BTCUSDT</h1><span class="version">V16</span></div>
<span class="replay"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M3 5v5h5M3.5 10a9 9 0 1 1 .7 6M12 7v5l3 2"/></svg>历史回放</span></header>
<div class="grid">
<div class="col">
<section class="card" aria-label="选择回放时间">
  <div class="dateline" id="date"></div>
  <div class="line"><div class="price"><span id="price"></span> <small>USDT</small></div><span id="change"></span></div>
  <svg class="chart" viewBox="0 0 340 88" preserveAspectRatio="none" role="img" aria-label="截至当前时点，过去四小时每十五分钟收盘价">
    <defs><linearGradient id="fill" x1="0" y1="0" x2="0" y2="1"><stop offset="0%" stop-color="currentColor" stop-opacity=".24"/><stop offset="100%" stop-color="currentColor" stop-opacity="0"/></linearGradient></defs>
    <path d="M2 10 H338 M2 44 H338 M2 78 H338" stroke="#304155" stroke-dasharray="3 5" fill="none"/>
    <path id="area" fill="url(#fill)"/><path id="stroke" stroke="currentColor" stroke-width="2.3" vector-effect="non-scaling-stroke" fill="none" stroke-linecap="round" stroke-linejoin="round"/>
    <circle id="dot" cx="335" r="4" fill="currentColor"/>
  </svg>
  <div class="times"><span id="left"></span><span>币安永续 · 15 分钟收盘价</span><span id="right"></span></div>
  <div class="steps">
    <button id="prev" aria-label="前 15 分钟">←</button>
    <input id="cursor" type="range" min="0" step="1" aria-label="七天回放，步长十五分钟">
    <button id="next" aria-label="后 15 分钟">→</button>
  </div>
  <div class="jumps">
    <button id="confirmed">空头确认<small>12/16 14:00</small></button>
    <button id="night">夜间偏多<small>12/19 00:30</small></button>
    <button id="breakout">突破前高<small>12/19 08:45</small></button>
    <button id="snapshot">截图时点<small>12/19 09:00</small></button>
  </div>
</section>
<section class="official card" aria-live="polite">
  <b id="original"></b><div><div class="muted">原版 V16 · 多日趋势</div><div id="reason"></div></div>
</section>
<details id="after"><summary><span><b>事后复核</b> 30 / 45 / 60 分钟方向</span></summary><div id="outcomes"></div></details>
</div>
<div class="col">
<section id="stages" class="vs-panel card" aria-label="趋势阶段" aria-live="polite"></section>
<div class="explain"><b>怎么看这三个阶段</b>萌芽看小时价格和主动成交，形成看当根 15 分钟触发，确认只跟随原版 V16。阶段可回退或跳过，不能按级别推断胜率。前两级不发交易信号。</div>
</div></div>
<footer><span>2026.12.12 — 12.19 · 北京时间</span><span>672 次复核 · 离线研究版</span></footer>
<noscript>请在支持 JavaScript 的浏览器中打开此回放。</noscript>
</main>
<script>
'use strict'
/*LOGIC*/
const {keys,rows,warm,opens}=/*DATA*/
const get=id=>document.getElementById(id)
const {n,time,color,name}=V16View
const points=rows.map(values=>Object.fromEntries(keys.map((k,i)=>[k,values[i]])))
const prices=warm.concat(points.map(r=>r.c))
const slider=get('cursor')
const max=points.length-1
slider.max=max
const jumps={confirmed:points.findIndex(x=>x.phase==='建立'),night:points.findIndex(x=>x.t===1797611400000),breakout:max-1,snapshot:max}
// Kept out of the phase calculation. Read later prices only on explicit review.
get('after').ontoggle=()=>{
  if (!get('after').open) return
  const i=+slider.value,r=points[i],out=get('outcomes')
  if (!r.side) {
    out.textContent='本次没有方向，跳过对错统计。'
    return
  }
  // opens[i] is the open of the candle ending at t, so opens[i+2] is at t+15m.
  const entry=opens[i+2]
  if (!entry || !opens[i+4]) {
    out.textContent='回放截止 12-19 09:00，后续行情不足，暂时无法判断。可切换到「空头确认」或「夜间偏多」查看完整示例。'
    return
  }
  const scores=[30,45,60].map(minutes=>{
    const exit=opens[i+2+minutes/15]
    if (!exit) return `<div class="score"><span>${minutes} 分钟</span><span>—</span><span>—</span><span>缺数据</span></div>`
    const pct=(exit/entry-1)*100, ok=(exit-entry)*r.side>0
    return `<div class="score"><span>${minutes} 分钟</span><span>${n(exit)}</span><span>${pct>0?'+':''}${pct.toFixed(2)}%</span><span style="color:${color(ok?1:-1)}">${ok?'命中':'未中'}</span></div>`
  })
  out.innerHTML=`<p>回放偏${name(r.side)} · 延迟 15 分钟 · ${time(r.t+900000).slice(-5)} 开盘 ${n(entry)}。</p>${scores.join('')}<small>显示标的涨跌，平盘计未中。仅核对所选时点方向，未计费用，不代表持仓收益。</small>`
}
function show(i) {
  i=Math.min(max,Math.max(0,i))
  const r=points[i],v=prices.slice(i,i+17)
  slider.value=i
  get("after").open=false
  get("outcomes").replaceChildren()
  slider.setAttribute('aria-valuetext',time(r.t))
  get('date').textContent='2026-'+time(r.t)+' · 北京时间'
  get('price').textContent=n(r.c)
  const pct=(v[16]/v[0]-1)*100,ink=color(pct)
  get('change').textContent='4h '+(pct>0?'+':'')+pct.toFixed(2)+'%'
  get('change').style.color=ink
  const min=Math.min(...v),range=Math.max(...v)-min||1
  const y=p=>78-68*(p-min)/range
  const path='M'+v.map((p,j)=>(4+331*j/16).toFixed(2)+' '+y(p).toFixed(2)).join(' L')
  document.querySelector('.chart').style.color=ink
  get('area').setAttribute('d',path+' L335 88 H4 Z')
  get('dot').setAttribute('cy',y(r.c))
  get('stroke').setAttribute('d',path)
  get('left').textContent=time(r.t-14400000).slice(-5)
  get('right').textContent=time(r.t).slice(-5)
  get('prev').disabled=i===0
  get('next').disabled=i===max
  for (const [key,idx] of Object.entries(jumps)) get(key).setAttribute('aria-pressed',String(i===idx))
  get('original').textContent=name(r.official)
  get('original').style.color=color(r.official)
  get('reason').textContent=r.official?time(r.since)+' 建立'+(r.phase==='建立'?'':' · '+r.phase):r.why
  V16View.render(get('stages'),r)
}
for (const [key,idx] of Object.entries(jumps)) get(key).onclick=()=>show(idx)
slider.oninput=()=>show(+slider.value)
get('prev').onclick=()=>show(+slider.value-1)
get('next').onclick=()=>show(+slider.value+1)
show(max)
</script></body></html>
