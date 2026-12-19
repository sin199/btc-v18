// Render only engine-generated labels and numbers. No external text or order controls.
const V16View = (() => {
  const n = x => x.toLocaleString('en-US',{minimumFractionDigits:1,maximumFractionDigits:1})
  const signed = x => (x>0?'+':'')+n(x)
  const name = s => s>0?'多':s<0?'空':'观望'
  const color = s => s>0?'#50dfbb':s<0?'#ff8a99':'#ffcf74'
  const time = t => new Date(t+28800000).toISOString().slice(5,16).replace('T',' ')
  const next = (t,h) => time(t-t%(h*3600000)+h*3600000)
  function render(el,r,initiallyOpen=false) {
    if (!r) {
      el.hidden=true
      el.replaceChildren()
      return
    }
    const wasOpen=el.querySelector('details')?.open ?? initiallyOpen
    const {level,side,phase,day,adx,stack,band,di,spot,perp,bias,ema,t} = r
    const x=side||bias
    const rising=x>0
    const label=V16Stages.labels[level]
    const title=level===3?name(side)+'头 · '+phase:side?'偏'+name(side):'无偏向'
    const why=[]
    if (adx<=25) why.push('ADX 未超过 25')
    if (!stack) why.push('均线未顺排')
    else if (x && stack!==x) why.push('均线方向相反')
    if (x && di!==x) why.push('DI 未同向')
    if (!band || (x && band!==x)) why.push('布林带未顺势扩张')
    if (x && day===-x) why.push('日线强'+name(day)+'否决做'+name(x))
    const blocks=why.length?why.join('，')+'。':''
    const waiting=!bias?'小时收盘与 EMA20 持平。':
      '小时价格在 EMA20 '+(rising?'上':'下')+'方，'+
      [spot*bias<=0?'现货':'',perp*bias<=0?'永续':''].filter(Boolean).join('、')+'主动量差未同向。'
    const intro=[
      waiting,
      '小时价格与两市主动量差同向，15 分钟未触发。',
      '15 分钟'+r.fired+'。本根已触发，下一根重新判断。',
      time(r.since)+' 建立'+name(side)+'头。'+(phase==='衰减'?'部分条件已转弱，原版仍在跟踪。':'原版趋势仍有效。')
    ][level]
    const nextStep=x?(rising?'阳线收破 ':'阴线收破 ')+n(r.barrier)+
      (rising?'，或回踩均线收回':'，或反抽均线回落'):'先等小时价格和量差同向'
    const evidence = [
      ['小时收盘 / EMA20',n(r.hour)+' / '+n(ema),bias===x&&!!x],
      ['现货主动量差',signed(spot)+' BTC',spot*x>0],
      ['永续主动量差',signed(perp)+' BTC',perp*x>0],
      ['15 分钟触发',r.fired||'未触发',!!r.fired],
      ['4 小时 ADX > 25',n(adx)+(adx>r.prev?' ↑':adx<r.prev?' ↓':' →'),adx>25],
      ['4 小时均线',stack?name(stack)+'头排列':'未顺排',stack===x&&!!x],
      ['4 小时 DI',di?'偏'+name(di):'持平',di===x&&!!x],
      ['4 小时布林带',band===1?'向上扩张':band===-1?'向下扩张':'未定向扩张',band===x&&!!x],
      ['日线过滤',day==null?'样本不足，未否决':day?'强'+name(day):'无强趋势',day==null?null:!x?!day:day!==-x]
    ]
    const detail = evidence.map(([k,v,ok])=>
      `<div class="vs-row"><span>${k}</span><b>${v}</b><i data-pass="${ok}" aria-label="${ok?'通过':ok===null?'未使用':'未通过'}">${ok?'✓':ok===null?'–':'×'}</i></div>`
    ).join('')
    const lanes=V16Stages.labels.slice(1).map((s,i)=>
      `<span ${i+1===level?'aria-current="step"':''}><i>0${i+1}</i>${s}</span>`
    ).join('')
    el.style.setProperty('--vs-accent', color(side))
    el.hidden=false
    el.innerHTML=`
      <div class="vs-flex"><span class="vs-tag">${level===3?'V16 原版跟踪':'盘中观察 · 仅供研究'}</span><span>${time(t).slice(-5)} 收盘</span></div>
      <div class="vs-title"><strong>${label}</strong><b>${title}</b></div>
      <div class="vs-lanes" aria-label="当前阶段">${lanes}</div>
      <div class="vs-intro">${r.ended?'上一段趋势刚结束。':''}${intro}</div>
      ${level===1?`<div class="vs-hint">本根需${nextStep}。</div>`:''}
      ${(level===1||level===2)&&blocks?`<div class="vs-blocks"><b>原版仍观望</b>${blocks}</div>`:''}
      ${level===2?'<div class="vs-risk">触发不代表胜率提高，不能当作入场信号。</div>':''}
      <details ${wasOpen?'open':''}>
        <summary>核对条件${x?' · 按'+name(x)+'头方向检查':''}</summary>
        ${detail}
        <div class="vs-note">量差为最近四个完整小时的主动买量减主动卖量。4 小时收盘 ${n(r.close4)}，EMA20 / 50 / 200 依次为 ${r.averages.map(n).join(' / ')}。</div>
        <div class="vs-note">下一次复核 ${next(t,0.25).slice(-5)} · 4 小时更新 ${next(t,4).slice(-5)} · 日线更新 ${next(t,24)}（北京时间）</div>
        ${level===3?'<div class="vs-note">此处重查建立条件。跟踪中的退出规则独立运行。</div>':''}
      </details>`
  }
  return {render,n,time,name,color}
})()
