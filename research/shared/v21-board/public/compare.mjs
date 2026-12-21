import {date, num, money, signed, tint, equity} from './plot.mjs'
import {icon, coin} from './icons.mjs'
import {tradePath} from './trade-path.mjs'
import {versions, name, summarize, live21, loadLegacy, netMark, five} from './four.mjs'

const $=key=>document.getElementById(key)
const active=()=>!['#live','#paper','#replay','#model'].includes(location.hash)
const info={V15:['盘中方向','5 分钟','pulse'],V16:['趋势建立','15 分钟','rise'],
            V17:['方向复核','5 分钟','stack'],V21:['双所确认','8 小时','bolt']}
const state={minutes:30,side:0,size:1000,version:'V15',index:0,page:0}
const pageSize=8
let rows, tape, historicalError=false, pathError=false, archiveStarted=false
let earlier, sending=false, attempted=0, connected=false
let latest={}, redraw
const escape=s=>String(s??'').replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('>','&gt;').replaceAll('"','&quot;')
const color=(v,s)=>`<b class="${tint(v)}">${s}</b>`
const sideLabel=s=>s>0?'做多':s<0?'做空':'观望'
const badge=s=>`<span class="tag ${s?tint(s):'neutral'}">${sideLabel(s)}</span>`
const button=(key,v,html,c='',disabled=false)=>`<button type="button" data-four="${key}" data-arg="${v}" class="${c}" ${disabled?'disabled':''}>${html}</button>`
const segment=(k,opts)=>`<div class="segment">${opts.map(([v,label])=>`<button data-four="${k}" data-arg="${v}" aria-pressed="${state[k]===v}">${label}</button>`).join('')}</div>`
const current=r=>r['m'+state.minutes]
const amount=x=>signed(state.size*x/10000)
const available=()=>rows?.filter(r=>(r.version===state.version)&&(!state.side||r.side===state.side)).reverse()||[]
const transition=()=>{if(active()&&redraw)redraw()}

function startArchive(){
  if(archiveStarted)return
  archiveStarted=true
  const json=async file=>{
    const r=await fetch('./'+file+'.json')
    if(!r.ok)throw Error('Cannot load '+file)
    return r.json()
  }
  json('compare').then(data=>{
    if(!data.length)throw Error('No records')
    rows=data
  }).catch(()=>historicalError=true).finally(transition)
  json('tape').then(data=>tape=data).catch(()=>pathError=true).finally(transition)
  json('legacy-snapshot').then(data=>{
    if(!earlier){earlier=data;transition()}
  }).catch(()=>{})
}
export async function refreshEarlier(){
  if(!active()||sending||document.hidden)return
  sending=true
  attempted=Date.now()
  updateSignals()
  try{
    const data=await loadLegacy()
    earlier=data;connected=true
  }catch{connected=false}
  finally{sending=false;updateSignals()}
}
export function tickEarlier(){
  if(!active()||document.hidden)return
  const now=Date.now()
  if(connected&&(now-earlier.asOf>90000||earlier.asOf-now>30000||
      Math.floor(now/five)!==Math.floor(earlier.asOf/five))){
    connected=false;attempted=0;updateSignals()
  }
  if(!sending&&(!attempted||now-attempted>=60000||now<attempted))refreshEarlier()
}

function card(v,m,book,online){
  const [desc,interval,ic]=info[v]
  const valid=online&&m?.side!=null
  const old=!valid&&m?.side!=null
  const status=valid?badge(m.side):`<span class="tag neutral">${old?'快照':(v==='V21'?latest.busy:sending)?'核验中':'暂停'}</span>`
  let detail='等待完整行情'
  if(m?.side){
    const value=netMark(m.entry,book.price,m.side)
    detail=`${date(m.signalTime)} · ${m.entry?'入场 '+num(m.entry):'待确认入场'}`+
      (valid&&value!=null?` · ${color(value,money(value))}`:'')
  }else if(m?.why)detail=escape(m.why)
  if(valid&&m?.paperNote)detail=escape(m.paperNote)
  const ts=book?.asOf?date(book.asOf):'尚无数据'
  const signal=m?.side!=null?(old?'上次':'')+sideLabel(m.side):'未确认'
  const trigger=m?.signalTime?date(m.signalTime,'all'):'—'
  const due=m?.side&&m?.due?date(m.due):'—'
  return `<section class="panel modelCard ${v}"><div class="row"><h2><span class="modelIcon">${icon(ic,18)}</span>${name(v)}</h2><span class="muted">${desc}</span></div>
    <div class="cardStatus">${status}<b class="${valid&&m.side?tint(m.side):''}">${valid?(m.side?(m.paperNote?'仅方向':'跟踪中'):'无新开仓'):signal}</b></div>
    <div class="cardWhy">${detail}</div>
    <div class="row cardTime"><span>${m?.t?date(m.t)+' 判断':interval+' 判断'}</span>
    ${v==='V21'?'<a class="details" href="#paper">模拟账本</a>':''}${button('details',v,'详情','linkBtn')}</div>
    <template id="explain-${v}"><div class="signalText"><h2>${name(v)} · ${desc}</h2>
      <p>${valid?'判断快照':'实时判断暂停，仅保留最近数据'}　${ts}</p>
      <div class="terms"><p>判断周期<b>${interval}</b></p><p>方向<b>${signal}</b></p>
      <p>最近判断<b>${m?.t?date(m.t,'all'):'—'}</b></p>
      <p>开仓信号<b>${trigger}</b></p><p>模拟入场价<b>${num(m?.entry)}</b></p>
      <p>预计到期<b>${due}</b></p>${Number.isFinite(m?.stop)?`<p>原规则参考线<b>${num(m.stop)}</b></p>`:''}</div>
      <p>${escape(m?.why||'尚无有效判断')}</p>
      ${m?.last?`<p>最近结束的原版信号　${sideLabel(m.last.side)}<br>${date(m.last.signalTime)} 触发，${date(m.last.exitTime)} ${escape(m.last.exitWhy)}。${m.last.entry?'模拟入场 '+num(m.last.entry)+'，退出 '+num(m.last.exit)+'。':''}</p>`:''}
      <p>${v==='V21'?'北京时间 08 时只更新趋势，00、16 时允许再次入选。':v==='V16'?'趋势启动只算一次。后续复核不会重复开仓。':v==='V17'?'V17.1 在 V15 发信后再等一根五分钟线进行复核。':'沿用 V15 主方向与失效条件。'} 有效状态可跨多次检查，不表示每次都新开仓。</p>
      <p>卡片浮动按触发 5 分钟后的开盘价和本次报价估算，收线后确认，扣双边费滑，未计资金费。下方 90 天对比采用统一退出。</p>
    </div></template></section>`
}

function updateSignals(){
  if(!active()||!$('four-live'))return
  const {feed,points,online,busy,paper}=latest
  const count=(connected?earlier.models.filter(m=>m.side!=null).length:0)+(online?1:0)
  const best=[online&&feed,connected&&earlier].filter(Boolean).sort((a,b)=>b.asOf-a.asOf)[0]
  const ts=best?.asOf
  const price=best?.bn?.price??best?.price
  $('pair').innerHTML=coin+'<h1>BTCUSDT</h1><span class="tag neutral">币安永续</span>'+(price?`<b class="fourPrice">${num(price)}</b>`:'')
  $('health').className=count===4?'ok':count?'stale':''
  $('health').textContent=(busy||sending?'正在核验':count?count+'/4 在线':'监测暂停')+(ts?' · '+date(ts,'time'):'')
  $('health').title='币安 V15、V16、V17.1 与币安及 Bybit 双所 V21'
  $('refresh').disabled=!!(busy||sending)
  $('alert').hidden=count===4||(!earlier&&!feed&&!!(busy||sending))
  $('alert').textContent='快照只显示上次判断。未核验的版本暂停发出新信号，历史回放仍可使用。'
  const v21=live21(feed,points.at(-1))
  if(v21?.side&&online){
    const trade=paper?.venues?.bn
    v21.entry=trade?.entry??null
    if(!trade){
      v21.paperNote=paper?.kind==='late'?'收到时已过模拟入场时间':'等待本机留档'
      v21.why=v21.paperNote
    }
  }
  $('four-live').innerHTML=versions.map((v,i)=>v==='V21'?
    card(v,v21,feed&&{price:feed.bn.price,asOf:feed.asOf},online):
    card(v,earlier?.models?.[i],earlier,connected)).join('')
}
export function updateMarket(input){
  latest=input
  updateSignals()
}

function matrix(){
  if(!rows)return `<div class="panel loading">${historicalError?button('retry',0,'重新加载历史'):'正在读取四版信号…'}</div>`
  const groups=summarize(rows,state.minutes,state.side,state.size)
  const chosen=groups.find(g=>g.version===state.version)
  const {n,gross,fees,funding,mean}=chosen
  const rate=bp=>color(bp,signed(bp/100,4)+'%')
  const costs=n?`<div class="costs"><strong>${name(chosen.version)} 笔均</strong>
    <span>毛收益 ${rate(gross/n)}</span><span>手续费与滑点 ${rate(-fees/n)}</span>
    <span>资金费 ${rate(funding/n)}</span><span>净收益 ${rate(mean)}</span></div>`:''
  const line=({version:v,list,n,long,short,win,right,mean,total})=>{
    const plot=n?equity(list.map(r=>({netBp:current(r).net})),v):''
    const percent=count=>n?num(100*count/n,1)+'%':'—'
    return `<button class="modelRow ${v}" aria-pressed="${state.version===v}" data-four="model" data-arg="${v}">
      <span class="versionName"><i></i>${name(v)}</span>
      <span>${n}<small>多 ${long} / 空 ${short}</small></span>
      <span data-caption="方向命中">${percent(right)}</span>
      <span data-caption="费后胜率">${percent(win)}</span>
      <span data-caption="笔均净收益">${n?color(mean,signed(mean/100,3)+'%'):'—'}</span>
      <span data-caption="净额 USDT">${n?color(total,signed(total)):'—'}</span>
      <span class="tinyCurve">${plot}</span>${icon('right',16)}</button>`
  }
  return `<section class="panel compareBox">
    <div class="row compareHead"><div><h2>${icon('chart',20)}开仓表现对比</h2><small>2026.09.17 – 12.15 · 90 天 · UTC　点选版本查看回放</small></div>
      <div class="tableControls">${segment('side',[[0,'全部'],[1,'做多'],[-1,'做空']])}
        ${segment('minutes',[[30,'30 分钟'],[60,'60 分钟']])}
        <label class="select"><span>每笔</span><select aria-label="每笔名义金额" id="size">${[100,500,1000,5000,10000].map(v=>`<option value="${v}" ${v===state.size?'selected':''}>${num(v,0)} USDT</option>`).join('')}</select>${icon('down',15)}</label>
      </div></div>
    <div class="modelRow headings"><span>版本</span><span>开仓笔数</span><span>方向命中率</span><span>费后胜率</span><span>笔均净收益</span><span>累计净额 · USDT</span><span>逐笔走势</span><span></span></div>
    ${groups.map(line).join('')}${costs}
    <div class="compareNote">${icon('info',16)}<div>信号后 5 分钟入场，第 ${state.minutes} 分钟退出，持有 ${state.minutes-5} 分钟。含双边手续费、滑点与资金费。<br>方向命中指入场至退出毛收益为正。V16、V21 样本少，净额逐笔相加，持仓可重叠。曲线独立缩放。</div></div>
  </section>`
}
function detail(r,count,path){
  if(!r)return `<section class="panel empty" id="inspect">${name(state.version)} 在所选方向没有开仓记录。${button('side',0,'查看全部方向','linkBtn')}</section>`
  const {minutes,index}=state
  const x=current(r)
  const exitTime=r.t+minutes*60000
  const term=(label,s)=>`<p>${label}<b>${s}</b></p>`
  const nav=(d,disabled)=>button('step',d,icon(d<0?'left':'right')+`<span class="srOnly">${d<0?'较新':'较早'}一笔</span>`,'',disabled)
  return `<div class="dashboard" id="inspect">
    <section class="panel replayChart"><div class="row">
      <h2>${icon('pulse',20)}${name(r.version)} 回放</h2>
      <div class="pager">${nav(-1,index===0)} ${index+1} / ${count} ${nav(1,index+1===count)}
      ${path?`<button class="icon expand" aria-label="放大图表" data-action="expand">${icon('expand')}</button>`:''}</div>
    </div>
    <div class="legend">${date(r.t,'all')} 信号 · 5 分钟线<b class="blue">入场</b><b>退出</b></div>
    <div id="chart" class="plot">${path?'':pathError?'行情与成交记录无法核对，已暂停绘图':'正在读取 K 线…'}</div>
    ${path?`<div class="pathRange">持有期间最大浮盈 ${color(path.mfe,money(path.mfe))}　最大浮亏 ${color(path.mae,money(path.mae))} · 未扣费</div>`:''}
    </section>
    <aside class="panel order compareOrder"><div class="row"><h2>${icon('list',20)}模拟盈亏</h2>${badge(r.side)}</div>
    <div class="outcome"><strong class="${tint(x.net)}">${amount(x.net)} USDT</strong>${money(x.net)}</div>
    <div class="terms">${term('入场 · '+date(r.t+five),num(r.entry))}
    ${term('退出 · '+date(exitTime),num(x.exit))}
    ${term('毛盈亏',amount(x.gross))}
    ${term('手续费与滑点',amount(x.net-x.gross-x.funding))}
    ${term('资金费收支',signed(x.funding*state.size/10000,4))}</div>
    <small>每笔 ${num(state.size,0)} USDT，单边手续费 0.05%、滑点 0.02%。表内为滑点前价格，按统一时限退出。</small></aside>
  </div>`
}

function ledger(list){
  const {page,index,version}=state
  const first=page*pageSize, pages=Math.ceil(list.length/pageSize)
  const pageButton=(d,end)=>button('page',d,icon(d<0?'left':'right')+`<span class="srOnly">${d<0?'上一页':'下一页'}</span>`,'',end)
  return `<section class="panel trades"><div class="row sectionhead"><h2>${icon('list',20)}${name(version)} 逐笔明细</h2>${button('csv',0,icon('download',16)+'导出 CSV','soft')}</div>
  <div class="scroll"><table><thead><tr><th>信号时间 · 北京</th><th>方向</th><th>入场价</th><th>退出价</th><th>毛收益</th><th>净额 · USDT</th><th></th></tr></thead>
    <tbody>${list.slice(first,first+pageSize).map((r,j)=>{
      const x=current(r)
      return `<tr data-four="pick" data-arg="${first+j}" class="${first+j===index?'selected':''}"><td><button>${date(r.t)}</button></td><td>${badge(r.side)}</td>
      <td>${num(r.entry)}</td><td>${num(x.exit)}</td><td>${money(x.gross)}</td><td>${color(x.net,amount(x.net))}</td><td>${icon('right',16)}</td></tr>`
    }).join('')}</tbody>
  </table></div>
  <div class="row tableFoot"><span>共 ${list.length} 笔 · 选择记录查看回放</span><div class="pager">${pageButton(-1,!page)} ${page+1} / ${pages} ${pageButton(1,page+1===pages)}</div></div></section>`
}

function download(){
  const data=[['版本','判断时间UTC+8','方向','入场时间UTC+8','入场价','退出时间UTC+8','退出价','毛基点','费用及滑点基点','资金费收支基点','净基点','名义金额USDT','净额USDT']]
  for(const r of available()){
    const x=current(r)
    data.push([name(r.version),date(r.t,'all'),sideLabel(r.side),date(r.t+five,'all'),r.entry,
      date(r.t+state.minutes*60000,'all'),x.exit,x.gross,x.gross+x.funding-x.net,x.funding,
      x.net,state.size,state.size*x.net/10000])
  }
  const a=document.createElement('a')
  a.href=URL.createObjectURL(new Blob(['\uFEFF'+data.map(row=>row.join(',')).join('\r\n')],{type:'text/csv;charset=utf-8'}))
  a.download=`BTC-${name(state.version)}-${state.minutes}m-${state.side}-${state.size}.csv`
  a.click()
  setTimeout(()=>URL.revokeObjectURL(a.href),1000)
}

export function showCompare(input,render){
  latest=input;redraw=render
  startArchive()
  const list=available(), r=list[state.index]
  let path=null
  if(r&&tape){
    try{path=tradePath(tape,r,state.minutes)}catch{pathError=true}
  }
  $('app').innerHTML='<div id="four-live"></div>'+matrix()+
    (rows?detail(r,list.length,path):'')+(r?ledger(list):'')
  tickEarlier()
  updateSignals()
  return path
}

document.addEventListener('change',e=>{
  if(active()&&e.target.id==='size'){state.size=+e.target.value;transition()}
})
document.addEventListener('click',e=>{
  if(!active())return
  const b=e.target.closest('[data-four]')
  if(!b)return
  const {four:k,arg:v}=b.dataset
  if(k==='details'){
    $('explanation').innerHTML=$('explain-'+v).innerHTML
    $('explain').showModal()
    return
  }
  if(k==='retry'){location.reload();return}
  if(k==='csv'){download();return}
  if(k==='model'||k==='side'){
    if(k==='model')state.version=v
    else state.side=+v
    state.index=state.page=0
  }else if(k==='minutes')state.minutes=+v
  else if(k==='pick'||k==='step'){
    state.index=(k==='step'?state.index:0)+Number(v)
    state.page=Math.floor(state.index/pageSize)
  }else if(k==='page'){
    state.page+=+v
    state.index=state.page*pageSize
  }else return
  transition()
  if(k==='pick'||k==='model')$('inspect')?.scrollIntoView({block:'start',behavior:'smooth'})
})
