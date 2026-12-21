import {showCompare,updateMarket,tickEarlier,refreshEarlier} from './compare.mjs'
import {readMarket} from './market.mjs'
import {evaluate} from './model.mjs'
import {simulate} from './paper.mjs'
import {LEDGER_KEY,loadLedger,saveLedger,updateLedger} from './ledger.mjs'
import {plot,equity,aggregate,num,signed,money,tint,date} from './plot.mjs'
import {icon,coin} from './icons.mjs'

const $=id=>document.getElementById(id)
const H=3600000, STEP=300000, names={bn:'币安',by:'Bybit'}
const clocks={original:['原时点 · 000','s000','early'],wait:['只延迟入场','s000','wait'],late:['进出延迟 4 小时','s000','late'],rescan:['趋势费率重筛 · 110','s110','late'],all:['全部重筛 · 111','s111','late']}
const stops={base:'到期平仓',fixed:'固定止损 1%',trail:'移动止损'}
const reasons={expiry:'到期平仓',fixed:'固定止损',trail:'移动止损',missing:'无法估价'}
const route=()=>location.hash==='#paper'?'live':
  ['live','replay','model'].includes(location.hash.slice(1))?location.hash.slice(1):'compare'
const state={venue:'bn',interval:'15',filter:'both',rule:'original',mode:'base',selected:null,page:0,ma:true}
let feed,points=[],history=[],online=false,busy=false,failed='',plotSettings,rows=[],pageSize=8,loading=true
let storage
try { storage = window.localStorage } catch { /* Private browsing may deny access. */ }
let {ledger,error: ledgerError} = loadLedger(storage)
const paperStatuses = {
  pending:'待核入场', open:'持仓中', closed:'已结算', missing:'待补数据', expired:'缺数据，无法结算'
}
const paperReasons = {
  context:'例行趋势更新', trend:'双所趋势未确认', funding:'资金费条件未通过',
  first:'首次入选', confirmed:'同段再确认', watch:'观望'
}
const kpi=(title,value,cls='')=>`<div class="metric"><span>${title}</span><b class="${cls}">${value}</b></div>`
const direction=s=>s===1?'多头':s===-1?'空头':'未确认'
const chip=s=>`<span class="tag ${tint(s)}">${s>0?'做多':'做空'}</span>`
const btn=(a,x,t,c='')=>`<button type="button" data-action="${a}" data-value="${x}" class="${c}">${t}</button>`
const title=(i,t)=>`<h2>${icon(i,20)}${t}</h2>`
function segment(key,choices){
  return `<div class="segment">${(key==='filter'?['both','1','-1'].map(k=>[k,choices[k]]):Object.entries(choices)).map(([v,t])=>`<button data-action="${key}" data-value="${v}" aria-pressed="${state[key]===v}">${t}</button>`).join('')}</div>`
}
function select(k,label,choices){
  return `<label class="select"><span>${label}</span><select data-choice="${k}" aria-label="${label}">${Object.entries(choices).map(([v,t])=>`<option value="${v}" ${state[k]===v?'selected':''}>${t}</option>`).join('')}</select>${icon('down',16)}</label>`
}
function refreshHealth(){
  if(route()==='compare')return updateMarket({feed,points,online,busy,paper:currentPaper()})
  $('health').className=online?'ok':busy?'':'stale'
  $('health').textContent=(busy?'正在刷新':online?'双所在线':'监测暂停')+(feed?' · '+date(feed.asOf,'time'):'')
  $('refresh').disabled=busy
  $('alert').hidden=online||route()!=='live'||!failed
  $('alert').textContent=failed?failed+(feed?'。仅展示 '+date(feed.asOf,'all')+' 的行情快照，暂停信号。':'。请稍后重试。'):''
}
function chartPanel(){
  const m=feed?.[state.venue]
  return `<div class="panel market">
    <div class="quote"><div><strong>${m?num(m.price):'—'}</strong><span> USDT</span></div>
      ${m?`<div class="daily"><b class="${tint(m.dayChange)}">${signed(m.dayChange)}%</b> 24h</div>`:''}
      <div class="periods">${segment('interval',{'5':'5分','15':'15分','60':'1时','240':'4时'})}${expand()}</div>
    </div>
    <div class="legend"><button data-action="ma" aria-pressed="${state.ma}" title="显示或隐藏均线">${icon('chart',16)} 均线</button><span id="averages"></span></div>
    <div id="chart" class="plot">${!m?'等待行情…':''}</div></div>`
}
const expand=()=>`<button class="icon expand" title="放大图表" aria-label="放大图表" data-action="expand">${icon('expand')}</button>`
function criteria(i,label,value,pass){
  return `<div class="criterion">${icon(i)}<span>${label}</span><b class="${pass?'up':''}">${value}</b></div>`
}
function currentPaper(){
  const current = points.at(-1)
  const record = ledger.decisions.at(-1)
  return record?.t===current?.t ? record : undefined
}

function paperPanel(){
  const records = ledger.decisions.slice(-12).reverse()
  const output = records.map(record=>{
    const trade = record.venues?.[state.venue]
    const label = record.kind==='late'?'迟到，未模拟':record.kind==='watch'?'观望':paperStatuses[trade?.status]??'待核入场'
    const net = trade?.status==='closed'?trade.netBp:null
    const status = record.side?chip(record.side)+' '+label:label
    return `<tr><td>${date(record.t,'all')}</td><td>${status}</td>
      <td>${num(trade?.entry)}</td><td>${num(trade?.status==='open'?null:trade?.exit)}</td>
      <td><b class="${tint(net)}">${Number.isFinite(net)?money(net):'—'}</b></td>
      <td>${date(record.observedAt,'all')}</td></tr>`
  })
  return `<section id="paper" class="panel trades paperLedger" aria-label="本机模拟账本">
    <div class="row sectionhead">${title('list','本机模拟账本')}
      ${records.length?btn('paper-csv','',icon('download',16)+'导出 CSV','soft'):''}</div>
    ${ledgerError?'<p class="paperNote" role="status">本机存储不可用，当前记录可能在刷新后丢失。</p>':''}
    ${records.length?`<div class="scroll"><table>
      <thead><tr><th>判断时刻</th><th>${names[state.venue]}状态</th><th>入场价</th><th>到期价</th><th>费后收益</th><th>首次收到</th></tr></thead>
      <tbody>${output.join('')}</tbody></table></div>`:
      '<p class="paperNote">尚无本机记录。打开看板时会保存当前核验通过的判断。</p>'}
    <div class="tableFoot">入场前收到的信号才计入模拟。展示最近 12 个时点，CSV 导出本机保存的全部记录。</div>
  </section>`
}

function signalPanel(){
  const p=points.at(-1),valid=online&&p
  const signal=valid?p.signal:0
  const paper=currentPaper()
  const label=!valid?(busy&&!failed?'连接中':'已暂停'):signal
    ? (paper?.kind==='fresh'?'模拟':'')+(signal>0?'做多':'做空')+(paper?.kind==='fresh'?'':'信号')
    : '观望'
  const tone=!valid?'off':signal?tint(signal):'wait'
  const why=!p?'等待两所行情同步后重新判断。':!valid?'上次判断为'+(p.window==='midnight'?'更新趋势，不开仓':p.signal?'模拟'+(p.signal>0?'做多':'做空'):'观望')+'。下方仅为快照记录。':p.window==='midnight'?'当前仅更新趋势，等待下个开仓时段。':!p.trend?'两所未同时确认同向的四小时趋势。':!p.chosen?'资金费率尚未共同支持趋势方向。':!p.prior?'本段首次入选，等待再次确认。':'三个条件均已满足，按原时点模拟。'
  const next=p?.t+8*H
  const ppos=valid&&paper?.venues?.[state.venue]
  return `<aside class="panel decision">
    <div class="row">${title('pulse','模型信号')}<span class="tag neutral">V21 · 000</span></div>
    <div class="signal ${tone}"><div class="symbol">${icon(valid?(signal?'bolt':'eye'):'pause',28)}</div><div><strong>${label}</strong><small>${valid?date(p.t)+' 判断':p?date(p.t)+' 历史判断':'双所数据待核验'}</small></div></div>
    <p class="reason">${why}</p>
    <div class="conditions">
    ${criteria('rise','双所趋势',p?direction(p.trend):'—',p&&p.trend)}
    ${criteria('fund','资金费率',p?(p.fund?'偏'+(p.fund>0?'多':'空'):'未一致'):'—',p&&p.chosen)}
    ${criteria('stack','同段此前入选',p?p.prior+' 次':'—',p&&p.prior)}
    </div>
    ${ppos?`<div class="holding">${ppos.status==='open'?`开仓 ${num(ppos.entry)} · 模拟净浮动 <b class="${tint(ppos.netBp)}">${money(ppos.netBp)}</b>`:paperStatuses[ppos.status]}</div>`:
      valid&&signal?`<div class="holding">${paper?.kind==='late'?'收到时已过模拟入场时间':'等待本机记录'}</div>`:''}
    <div class="next">${icon('clock',16)} ${valid?'下次主判断':'双所快照时间'} <b>${valid?date(next):feed?date(feed.asOf):'—'}</b></div>
    <a href="#model" class="details">查看判断依据</a>
    </aside>`
}
function results(){
  const [label,flag,clock]=clocks[state.rule]
  return history.filter(t=>t.venue===state.venue&&t[flag]&&(state.filter==='both'||t.side===+state.filter))
    .map(t=>({trade:t,...simulate(t,clock,state.mode)})).reverse()
}
function stats(){
  const priced=rows.filter(r=>Number.isFinite(r.netBp)).reverse()
  const n=priced.length
  if(!n)return `<div class="panel loading">${loading?'正在读取历史记录…':'回放数据不可用，请重新加载页面'}</div>`
  const sum=priced.reduce((s,r)=>s+r.netBp,0)
  const wins=priced.filter(r=>r.netBp>0).length
  const worst=Math.min(...priced.map(r=>r.netBp))
  const total=sum/100
  return `<div class="panel stats">
      <div class="row sectionhead"><div class="row">${title('chart',route()==='live'?'历史表现':'回放结果')}<span class="muted">2022.01.01 – 2026.12.15</span></div>
      ${segment('filter',{both:'全部','1':'做多','-1':'做空'})}</div>
      <div class="metrics">${kpi('模拟笔数',n)}${kpi('费后胜率',num(wins/n*100,1)+'%')}
      ${kpi('每笔净收益',money(sum/n),tint(sum))}
      ${kpi('单笔最差',money(worst),tint(worst))}
      <div class="curve">${kpi('累计净收益 · 单利',signed(total)+'%',tint(total))}${equity(priced)}</div></div>
      ${n<rows.length?`<p>另有 ${rows.length-n} 笔缺价，未计入汇总。</p>`:''}
    </div>`
}
function table(replay){
  if(!rows.length)return ''
  const pages=Math.ceil(rows.length/pageSize)
  const subset=replay?rows.slice(state.page*pageSize,(state.page+1)*pageSize):rows.slice(0,5)
  return `<div class="panel trades">
    <div class="row sectionhead">${title('list',replay?'逐笔明细':'最近历史信号')}
    ${replay?btn('csv','',icon('download',16)+'导出 CSV','soft'):'<a class="details" href="#replay">全部回放</a>'}</div>
    <div class="scroll"><table><thead><tr><th>模拟入场时间</th><th>方向</th><th>入场价</th><th>退出价</th><th>退出方式</th><th>净收益</th><th></th></tr></thead>
    <tbody>${subset.map(r=>`<tr data-action="trade" data-value="${r.trade.t}" class="${replay&&state.selected===r.trade.t?'selected':''}"><td><button>${date(r.entryTime,'all')}</button></td><td>${chip(r.trade.side)}</td><td>${num(r.entry)}</td><td>${num(r.exit)}</td><td>${reasons[r.reason]}</td><td class="${tint(r.netBp)}"><b>${r.netBp===null?'—':money(r.netBp)}</b></td><td>${icon('right',16)}</td></tr>`).join('')}</tbody></table></div>
    <div class="row tableFoot"><span>单边手续费 0.05% · 滑点 0.02% · 含资金费</span>
    ${replay?`<div class="pager"><button aria-label="上一页" data-action="page" data-value="-1" ${!state.page?'disabled':''}>${icon('left')}</button>${state.page+1} / ${pages}<button aria-label="下一页" data-action="page" data-value="1" ${state.page===pages-1?'disabled':''}>${icon('right')}</button></div>`:''}</div>
    </div>`
}
function monitored(){
  if(!points.length)return ''
  return `<div class="panel scanned"><div class="row sectionhead">${title('clock','近期模型判断')}<small>${online?'按行情重建':'快照重建'} · 不代表实际发出</small></div>
  <div class="slotgrid">${points.slice(-6).reverse().map(p=>`<div><small>${date(p.t)}</small><b>${p.signal?chip(p.signal):p.window==='midnight'?'更新趋势':'观望'}</b><span>${p.trend?direction(p.trend)+'趋势':'趋势未确认'}</span></div>`).join('')}</div></div>`
}
function playback(r){
  const compare=simulate(r.trade,clocks[state.rule][2],'base')
  const k=rows.indexOf(r)
  return `<div class="dashboard">
  <section class="panel replayChart"><div class="row">
  ${title('pulse','交易回放')}<div class="pager">
  <button data-action="step" data-value="-1" aria-label="较新一笔" ${k===0?'disabled':''}>${icon('left')}</button>
  ${k+1} / ${rows.length}<button data-action="step" data-value="1" aria-label="较早一笔" ${k===rows.length-1?'disabled':''}>${icon('right')}</button>
  ${expand()}</div></div>
  <div class="legend">${date(r.entryTime,'day')} · 5 分钟 <b class="blue">入场</b><b>退出</b>${r.stops.length?'<b class="dn">止损线</b>':''}</div>
  <div id="chart" class="plot"></div></section>
  <aside class="panel order"><div class="row">${title('list','模拟成交')}${chip(r.trade.side)}</div>
  <div class="outcome"><strong class="${tint(r.netBp)}">${r.netBp===null?'—':money(r.netBp)}</strong>${reasons[r.reason]}</div>
  <div class="terms"><p>入场 · ${date(r.entryTime)}<b>${num(r.entry)}</b></p><p>退出 · ${date(r.exitTime)}<b>${num(r.exit)}</b></p><p>持仓资金费<b>${signed(r.fundingBp)} 基点</b></p>
  <p>到期净收益<b>${money(compare.netBp)}</b></p>
  <p>相对到期变化<b class="${tint(r.netBp-compare.netBp)}">${r.netBp===null?'—':signed(r.netBp-compare.netBp)+' 基点'}</b></p></div>
  <small>${state.mode==='base'?'模拟入场为判断后 5 分钟开盘，到期按收盘价。':state.mode==='fixed'?'按价格逆向 1% 止损。遇跳空按更差开盘价，止损时刻标记至所在五分钟。':'初始止损 1%，顺向达 1% 后跟踪极值回撤 0.5%，下根生效。触发时间按五分钟标记。'}</small></aside>
  </div>`
}
function replay(){
  const r=rows.find(a=>a.trade.t===state.selected)||rows[0]
  state.selected=r?.trade.t
  plotSettings=r?{bars:r.trade.bars,step:STEP,trade:r,showMA:false}:null
  return `<div class="filters">${select('rule','入场规则',Object.fromEntries(Object.entries(clocks).map(([k,c])=>[k,c[0]])))}${select('mode','退出规则',stops)}<span class="muted">切换只影响历史模拟</span></div>`+
    (r?playback(r):'')+stats()+table(true)
}
function model(){
  const p=points.at(-1)
  const keys=[['close','收盘价'],['ema20','EMA 20'],['ema50','EMA 50'],['ema200','EMA 200'],['adx','ADX 14'],['plus','DI +'],['minus','DI −'],['gap','费率偏离 · 基点']]
  return `<div class="dashboard rules"><section class="panel">
  <div class="row">${title('pulse','双所判断依据')}<span class="tag neutral">${p?(online?'决策':'快照')+' · '+date(p.t):'未同步'}</span></div>
  <table><thead><tr><th>判断指标</th><th>币安</th><th>Bybit</th></tr></thead><tbody>${keys.map(([key,label])=>`<tr><td>${label}</td>${['bn','by'].map(v=>`<td>${num(p?.[v][key],key==='gap'?4:2)}</td>`).join('')}</tr>`).join('')}</tbody></table></section>${signalPanel()}</div>
  <section class="panel notes">${title('stack','V21 原时点规则')}
  <div class="copy"><div><h3>趋势与资金费</h3><p>两所已收四小时线的价格与 EMA 20、50、200 依次递减，正向 DI 更高且 ADX 大于 25，判为多头。空头反向。两所最近三次结算费率均值相对前 90 次中位数都偏低才支持多头，都偏高才支持空头。排除判断时刻的结算。</p></div>
  <div><h3>再次确认与执行</h3><p>北京时间 00、08、16 时更新趋势，08 时只更新。00、16 时同一趋势段的主时段已入选过，再度满足才模拟入场。趋势中断重新计数。判断后 5 分钟开盘入场，10 分钟后可确认价格，8 小时到期。双所决定方向，切换交易所仅改变报价和模拟成交。</p></div>
  <div><h3>历史与实时的边界</h3><p>页面打开时每分钟刷新。断流暂停，不下单或后台推送。线上用最近 999 根原生四小时线，历史使用五分钟聚合，可能有微小差异。回放仅统计存档主期，每笔等名义额，不计复利、深度和强平。净收益计入双边手续费、滑点及持有期结算费。</p></div>
  <div><h3>对照与止损</h3><p>000 保留原判断，110 在四小时后重查趋势和费率，111 还重算历史资格。后三种晚到期情形均在原时点后 12 小时退出。固定止损和移动止损仅供回放。重筛未通过稳定性检验，历史胜率不能解释为下一笔成功率。</p></div></div>
  <div class="links"><a href="https://github.com/sin199/btc-v18/blob/research/shared/research/shared/v21-clock/report.md" target="_blank" rel="noopener">第十轮研究报告</a><a href="${$('source').href}" target="_blank" rel="noopener">共享源码与协作说明</a></div></section>`
}
function draw(){
  if(!plotSettings)return
  if($('chart')){
    const values=plot($('chart'),plotSettings)
    if($('averages'))$('averages').innerHTML=state.ma&&values?`<b>MA20　${values[0]}</b><b>MA50　${values[1]}</b>`:''
  }
  if($('full').open)plot($('full').querySelector('.plot'),plotSettings)
}
function render(){
  const view=route()
  document.querySelectorAll('nav a').forEach(a=>a.classList.toggle('active',a.hash==='#'+view))
  if(view==='compare'){
    plotSettings=showCompare({feed,points,online,busy,paper:currentPaper()},render)
    draw()
    return
  }
  loadHistory()
  if(view==='live'){state.rule='original';state.mode='base'}
  if(history.length)rows=results()
  $('pair').innerHTML=coin+`<h1>BTCUSDT</h1><span class="tag neutral">永续</span>`+segment('venue',names)
  refreshHealth()
  plotSettings=null
  if(view==='live'){
    const m=feed?.[state.venue],size=Number(state.interval)
    if(m)plotSettings={bars:size===240?m.bars:aggregate(m.recent,size/5),step:size*60000,showMA:state.ma,quote:m.price}
    $('app').innerHTML=`<div class="dashboard">${chartPanel()}${signalPanel()}</div>`+paperPanel()+stats()+table(false)+monitored()
  }else $('app').innerHTML=view==='replay'?replay():model()
  draw()
}
function downloadCsv(values,name){
  const a=document.createElement('a')
  a.href=URL.createObjectURL(new Blob(['\uFEFF'+values.map(r=>r.join(',')).join('\r\n')],{type:'text/csv;charset=utf-8;'}))
  a.download=name
  a.click()
  setTimeout(()=>URL.revokeObjectURL(a.href),1000)
}
function exportCsv(){
  const values=[['市场','时钟','退出设置','判断时间北京时间','模拟入场北京时间','退出北京时间','方向','入场价','退出价','原因','资金费基点','净基点'],...rows.map(r=>[names[state.venue],clocks[state.rule][0],stops[state.mode],date(r.trade.t+(['rescan','all'].includes(state.rule)?4*H:0),'all'),date(r.entryTime,'all'),date(r.exitTime,'all'),r.trade.side===1?'多':'空',r.entry,r.exit,reasons[r.reason],r.fundingBp,r.netBp])]
  downloadCsv(values,`V21-${state.venue}-${state.rule}-${state.mode}-${state.filter}.csv`)
}
function exportPaper(){
  const iso=ms=>Number.isFinite(ms)?new Date(ms).toISOString():''
  const values=[['规则','判断时间 UTC','首次收到 UTC','行情时间 UTC','行情来源','类型','判断依据',
    '方向','市场','状态','计划入场 UTC','到期 UTC','参考入场价','到期价','资金费价格口径','资金费基点','费后基点']]
  for(const row of ledger.decisions){
    const markets=row.venues?['bn','by'].map(venue=>[venue,row.venues[venue]]):[['',null]]
    for(const [venue,trade] of markets){
      const closed=trade?.status==='closed'
      values.push(['V21 000',iso(row.t),iso(row.observedAt),iso(row.feedAsOf),row.source,row.kind,
        paperReasons[row.reason],row.side,venue,trade?.status,iso(trade?.entryTime),iso(trade?.due),
        trade?.entry,trade?.status==='open'?null:trade?.exit,closed?'到期收盘价近似':null,
        closed?trade.fundingBp:null,closed?trade.netBp:null])
    }
  }
  downloadCsv(values,'V21-paper-000.csv')
}
function change(key,v){
  state[key]=v
  if(['rule','filter'].includes(key)){state.selected=null;state.page=0}
  render()
}
document.addEventListener('change',e=>{if(e.target.dataset.choice)change(e.target.dataset.choice,e.target.value)})
document.addEventListener('click',e=>{
  const b=e.target.closest('[data-action]')
  if(!b)return
  const {action:a,value:v}=b.dataset
  if(a==='expand'){
    $('full').querySelector('h3').textContent=names[route()==='compare'?'bn':state.venue]+' · BTCUSDT 永续 · '+(route()==='live'?state.interval+' 分钟':'交易回放')
    $('full').showModal();draw()
  }else if(a==='csv')exportCsv()
  else if(a==='paper-csv')exportPaper()
  else if(a==='page'){state.page+=+v;render()}
  else if(a==='trade'||a==='step'){
    state.selected=a==='trade'?+v:rows[rows.findIndex(r=>r.trade.t===state.selected)+Number(v)].trade.t
    state.page=Math.floor(rows.findIndex(r=>r.trade.t===state.selected)/pageSize)
    if(route()!=='replay')location.hash='replay'
    else{render();if(a==='trade')scrollTo({top:0,behavior:'smooth'})}
  }else if(a==='ma')change(a,!state.ma)
  else change(a,v)
})
window.onhashchange=()=>{
  $('full').close()
  if($('explain').open)$('explain').close()
  if(route()==='live'){state.selected=null;state.page=0}
  render()
  if(location.hash==='#paper')$('paper')?.scrollIntoView?.({block:'start'})
  else scrollTo(0,0)
}
window.addEventListener('resize',draw)
window.addEventListener('storage',event=>{
  if(event.key!==LEDGER_KEY&&event.key!==null)return
  const saved=loadLedger(storage)
  if(!saved.error)ledger=saved.ledger
  ledgerError=saved.error
  if(route()==='live')render()
  else if(route()==='compare')refreshHealth()
})
$('close').onclick=()=>$('full').close()
$('refresh').innerHTML=icon('refresh',17)
$('source').innerHTML=icon('git',20)
let lastAttempt=0
async function observePaper(data,point,observedAt,source){
  const observe=()=>{
    if(document.hidden)return
    const saved=loadLedger(storage)
    const prior=!ledgerError&&!saved.error?saved.ledger:ledger
    const next=updateLedger(prior,data,point,observedAt,source)
    ledger=next
    ledgerError=saved.error
    if(!ledgerError&&next!==saved.ledger){
      const savedNext=saveLedger(storage,next)
      ledger=savedNext.ledger
      ledgerError=savedNext.error
    }
  }
  // Keep the read and write together when multiple tabs are open.
  if(window.navigator?.locks)return window.navigator.locks.request('btc-v21-paper',observe)
  observe()
}
async function refresh(){
  if(busy||document.hidden)return
  busy=true;lastAttempt=Date.now();refreshHealth()
  try{
    const {data,decisions,via}=await readMarket()
    feed=data;points=decisions;online=true;failed=''
    $('health').title=via+'读取两所公开数据'
    try { await observePaper(data,decisions.at(-1),Date.now(),via) }
    catch { ledgerError='本机账本无法保存' }
  }catch(err){
    online=false
    failed='行情同步失败'
    if(/[\u4e00-\u9fff]/.test(err.message))failed+=' · '+err.message
  }finally{
    busy=false
    if(['replay','compare'].includes(route()))refreshHealth()
    else render()
  }
}
function poll(){
  if(document.hidden)return
  tickEarlier()
  const now=Date.now()
  if(online&&(now-feed.asOf>90000||now-feed.asOf< -30000||Math.floor(now/(8*H))!==Math.floor(feed.asOf/(8*H)))){
    online=false;failed='等待最新判断数据';lastAttempt=0;render()
  }
  if(now-lastAttempt>=60000||now<lastAttempt)refresh()
}
$('refresh').onclick=()=>Promise.all([refresh(),refreshEarlier()])
document.addEventListener('visibilitychange',poll)
let started=false
function loadHistory(){
  if(started)return
  started=true
  fetch('./history.json').then(r=>r.json()).then(data=>{history=data}).catch(()=>{history=[]}).finally(()=>{
    loading=false
    if(route()!=='compare')render()
  })
}
setInterval(poll,5000)
render()
if(location.hash==='#paper')$('paper')?.scrollIntoView?.({block:'start'})
fetch('./snapshot.json').then(r=>r.json()).then(f=>{
  if(feed)return
  points=evaluate(f);feed=f;render()
}).catch(()=>{})
refresh()
