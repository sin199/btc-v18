import {netBP} from './v18/review.mjs'
import {check,F} from './v18/engine.mjs'
const $=id=>document.getElementById(id)
const money=n=>n.toLocaleString('en-US',{minimumFractionDigits:1,maximumFractionDigits:1})
const time=i=>new Date(1765843200000+F*(i+1)+28800000).toISOString().slice(5,16).replace('T',' ')
const pct=x=>(100*x).toFixed(2)+'%'
const signed=n=>(n>0?'+':'')+n.toFixed(2)
const color=n=>n>0?'up':n<0?'dn':''
const badge=s=>'<b class="badge '+color(s)+'">'+(s>0?'多':'空')+'</b>'
const why={none:'无合规窗口',below:'未过线或同分',missing:'缺少输入',opposite:'过线方向相反',cooldown:'冷却拦截',used:'已匹配其他事件',hit:'命中'}
function pressed(el,on){
 el.classList.toggle('on',on)
 el.setAttribute('aria-pressed',String(on))
}

export function evaluate(data,side,delay,fee,slip){
 const selected=x=>!side||x[1]===side
 const eventRows=data.events.filter(selected)
 const hits=new Map()
 const missed=[]
 for(const [e,s,first,i,reason,start,finish] of eventRows){
  check(Object.hasOwn(why,reason)&&Number.isInteger(e)&&[1,-1].includes(s)&&first<=e)
  if(i===null){missed.push({e,s,first,reason,start,finish});continue}
  check(reason==='hit'&&!hits.has(i)&&i<first&&e-i>=2&&e-i<=12)
  hits.set(i,{s,first,e,lead:(first-i)*300-15})
 }
 const rows=data.rows.filter(selected).map(([i,s,close,finish,entries,score,cut])=>{
  const event=hits.get(i),entry=entries[delay/5]
  check([1,-1].includes(s)&&Number.isInteger(i)&&(!event||event.s===s)&&score>=cut&&
    [score,cut,entry,close,finish].every(v=>Number.isFinite(v)&&v>0))
  return {i,s,close,finish,score,cut,entry,event,net:netBP(entry,finish,s,fee,slip),right:s*(finish-entry)>0}
 }).reverse()
 const n=rows.length,events=eventRows.length
 const early=rows.filter(r=>r.event?.lead>=600)
 const wrong=rows.filter(r=>!r.right),falseAlerts=rows.filter(r=>!r.event)
 const matched=rows.filter(r=>r.event)
 check(n&&events&&matched.length===hits.size&&new Set(rows.map(r=>r.i)).size===n)
 return {rows,wrong,missed,falseAlerts,early,hits:matched,n,events,correct:n-wrong.length,
  net:rows.reduce((total,r)=>total+r.net,0)/n,positive:rows.filter(r=>r.net>0).length}
}

function detail(r,delay){
 const lead=r.event?.lead
 const tag=!r.event?'未命中':lead>=600?'提前 ≥10 分':'普通命中'
 return '<details><summary class="ledger">'+badge(r.s)+'<span>'+time(r.i)+'</span><span>'+money(r.close)+'</span>'+
  '<span>'+(r.right?'正确':'错误')+'</span><span class="'+(r.event?'accent':'')+'">'+tag+'</span>'+
  '<strong class="'+color(r.net)+'">'+signed(r.net)+' bp</strong></summary>'+
  '<div class="expanded"><div>入场参考　'+time(r.i+delay/5)+' · '+money(r.entry)+' USDT<br>'+
  '到期收盘　'+time(r.i+12)+' · '+money(r.finish)+' USDT</div><div>方向分数　'+r.score.toFixed(5)+
  '　门槛　'+r.cut.toFixed(5)+'<br>'+(r.event?'收到至启动　'+Math.floor(lead/60)+' 分 '+lead%60+' 秒':'未匹配同向异动')+'</div></div></details>'
}
function missRow(r){
 return '<details><summary class="miss">'+badge(r.s)+'<span>'+time(r.e)+'</span>'+
  '<strong class="'+color(r.s)+'">'+signed(100*(r.finish/r.start-1))+'%</strong>'+
  '<span>'+why[r.reason]+'</span></summary><p class="note">起点 '+time(r.e-12)+' · '+money(r.start)+
  ' USDT　终点 '+money(r.finish)+' USDT<br>首次走出 0.25%　'+time(r.first)+'</p></details>'
}
function metrics(q){
 const items=[
  ['入场后方向正确率',pct(q.correct/q.n),q.correct+' / '+q.n+' 条'],
  ['异动捕捉率',pct(q.hits.length/q.events),q.hits.length+' / '+q.events+' 次'],
  ['异动误报率',pct(q.falseAlerts.length/q.n),q.falseAlerts.length+' 条未匹配'],
  ['异动漏报率',pct(q.missed.length/q.events),q.missed.length+' 次未捕捉'],
  ['每条净均值',signed(q.net)+' bp',q.positive+' 条净值为正',color(q.net)]
 ]
 $('metrics').innerHTML=items.map(([title,value,hint,cls])=>'<div>'+title+'<strong class="'+(cls||'')+'">'+value+'</strong><small>'+hint+'</small></div>').join('')
 $('lead').textContent='提前至少 10 分钟命中 '+q.early.length+' / '+q.events+' 次　·　模拟收盘后 15 秒收到'
 $('split').innerHTML=[1,-1].map(s=>{
  const a=q.rows.filter(r=>r.s===s)
  if(!a.length)return ''
  const right=a.filter(r=>r.right).length
  return '<span>'+badge(s)+'　'+right+' / '+a.length+' 正确 · '+pct(right/a.length)+'</span>'
 }).join('')
}

export function setup(load){
 let venue='okx',model='Onset',tab='history',page=10,book,loading=false
 function render(){
  $('historyName').textContent=(venue==='bn'?'币安':'OKX')+' · 历史复盘'
  for(const b of document.querySelectorAll('[data-model]'))pressed(b,b.dataset.model===model)
  for(const b of document.querySelectorAll('[data-tab]')){
   $(b.dataset.tab).hidden=b.dataset.tab!==tab
   pressed(b,b.dataset.tab===tab)
  }
  if(!book)return
  const side=+$('filter').value,delay=+$('delay').value,[fee,slip]=$('cost').value.split('/').map(Number)
  const values=rule=>evaluate(book[venue][rule],side,delay,fee,slip)
  const q=values(model)
  metrics(q)
  $('more').hidden=true
  if(tab==='evidence'){
   $('benchTitle').textContent='相同市场、方向、费用和延迟下的 90 日比较'
   const heads=['提醒','正确率','捕捉率','误报率','提前 ≥10 分','净均值 bp']
   $('bench').innerHTML='<table><thead><tr><th>版本</th>'+heads.map(x=>'<th>'+x+'</th>').join('')+
    '</tr></thead><tbody>'+['Onset','Price'].map(m=>{
     const v=values(m),fields=[v.n,pct(v.correct/v.n),pct(v.hits.length/v.events),pct(v.falseAlerts.length/v.n),v.early.length,signed(v.net)]
     return '<tr><th>'+(m==='Onset'?'V19 启动':'V18 量价')+'</th>'+fields.map((x,i)=>'<td data-label="'+heads[i]+'">'+x+'</td>').join('')+'</tr>'
    }).join('')+'</tbody></table>'
   const previous=m=>book[venue][m].prior.find(r=>r[0]===side)[4]
   $('prior').textContent='此前 180 天同方向提前命中　V19 '+previous('Onset')+' 次，V18 '+previous('Price')+' 次。此结果与最近 90 天分开。'
   return
  }
  let records
  if(tab==='history'){
   records=q[$('outcome').value]
   $('count').textContent='共 '+records.length+' 条 · 北京时间'
   $('rows').innerHTML=records.slice(0,page).map(r=>detail(r,delay)).join('')||'<p>没有符合条件的提醒</p>'
  }else{
   const groups=new Map()
   for(const r of q.missed)groups.set(r.reason,(groups.get(r.reason)||0)+1)
   const ordered=[...groups].sort((a,b)=>b[1]-a[1])
   const cause=$('cause').value
   $('cause').replaceChildren(new Option('全部原因',''),...ordered.map(([id])=>new Option(why[id],id)))
   if(groups.has(cause))$('cause').value=cause
   records=q.missed.filter(r=>!$('cause').value||r.reason===$('cause').value).reverse()
   $('missCount').textContent='显示 '+records.length+' / '+q.missed.length+' 次漏报'
   $('breakdown').innerHTML=ordered.map(([reason,count])=>
    '<div><span>'+why[reason]+'</span><meter max="'+q.missed.length+'" value="'+count+'"></meter><b>'+count+' 次</b></div>').join('')
   $('lost').innerHTML=records.slice(0,page).map(missRow).join('')
  }
  $('more').hidden=page>=records.length
 }
 function reset(){page=10;render()}
 for(const id of ['filter','cost','delay','outcome','cause'])$(id).onchange=reset
 for(const b of document.querySelectorAll('[data-model]'))b.onclick=()=>{model=b.dataset.model;reset()}
 for(const b of document.querySelectorAll('[data-tab]'))b.onclick=()=>{tab=b.dataset.tab;reset()}
 $('more').onclick=()=>{page+=20;render()}
 async function retry(){
  if(book||loading)return
  loading=true
  try{
   book=await load()
   for(const k of ['bn','okx'])for(const m of ['Onset','Price'])evaluate(book[k][m],0,5,5,2)
   render()
   $('archiveStatus').hidden=true
   $('review').hidden=false
  }catch{
   book=null
   $('archiveStatus').textContent='历史数据核验失败，请刷新重试。'
  }finally{loading=false}
 }
 retry()
 return {switchVenue:k=>{venue=k;reset()},retry}
}
