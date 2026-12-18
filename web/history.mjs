import {evaluate,prepare,reasonText} from './review.mjs'

const $=id=>document.getElementById(id)
const money=n=>n.toLocaleString('en-US',{minimumFractionDigits:1,maximumFractionDigits:1})
const time=t=>new Date(t+28800000).toISOString().slice(5,16).replace('T',' ')
const pct=x=>(100*x).toFixed(2)+'%'
const signed=n=>(n>0?'+':'')+n.toFixed(2)
const color=n=>n>0?'up':n<0?'dn':''
const badge=s=>'<b class="badge '+color(s)+'">'+(s>0?'多':'空')+'</b>'
const names={V18:'V18 完整版',Neutral:'Neutral',V15:'V15',V16:'V16','V17.1':'V17.1',R17x:'R17x',Combined:'组合'}
const pressed=(node,on)=>{
 node.classList.toggle('on',on)
 node.setAttribute('aria-pressed',String(on))
}

function pathChart(r,delay){
 const lo=Math.min(...r.path),hi=Math.max(...r.path)
 const points=r.path.map((v,i)=>[4+i*20,56-50*(v-lo)/(hi-lo||1)])
 const [x,y]=points[delay/5]
 return '<svg class="path" viewBox="0 0 248 62" role="img" aria-label="提醒后每五分钟收盘走势，圆点为延迟时刻的收盘">'+
  '<path d="M4 '+points[0][1]+'H244" stroke="var(--muted)" stroke-dasharray="3 4"/>'+
  '<polyline points="'+points.join(' ')+'" fill="none" stroke="var(--'+(r.finish>=r.close?'up':'dn')+')" stroke-width="2"/>'+
  '<circle cx="'+x+'" cy="'+y+'" r="3.5" fill="var(--gold)"/></svg>'
}
function detail(r,delay){
 const tag=r.hit?'提前命中':'未命中'
 const ahead=r.hit?'提前 '+(r.event.t-r.t)/60000+' 分钟命中':reasonText[r.reason]
 return '<details><summary class="ledger">'+badge(r.s)+'<span>'+time(r.t)+'</span><span>'+money(r.close)+'</span>'+
  '<span>'+(r.right?'正确':'错误')+'</span><span class="'+(r.hit?'accent':'')+'">'+tag+'</span>'+
  '<strong class="'+color(r.net)+'">'+signed(r.net)+' bp</strong></summary>'+
  '<div class="expanded"><div>入场参考　'+time(r.t+delay*60000)+' · '+money(r.entry)+' USDT<br>'+
  '到期收盘　'+time(r.t+3600000)+' · '+money(r.finish)+' USDT<br>'+
  '方向判断　'+(r.right?'正确':'错误')+'　·　'+ahead+'</div>'+
  '<div>'+pathChart(r,delay)+'<small>60 分钟收盘路径 · 圆点为延迟时刻</small></div></div></details>'
}
function missRow(e){
 return '<details><summary class="miss">'+badge(e.s)+'<span>'+time(e.t)+'</span>'+
  '<strong class="'+color(e.s)+'">'+signed(100*(e.finish/e.start-1))+'%</strong>'+
  '<span>'+reasonText[e.reason]+'</span></summary><p class="note">起点 '+time(e.t-3600000)+' · '+money(e.start)+
  ' USDT　→　终点 '+money(e.finish)+' USDT<br>首次走出 0.25%　'+time(e.first)+
  (e.detail?'<br>检查全部可提前提醒的时点　'+reasonText[e.detail]:'')+'</p></details>'
}

function table(models,key,archive){
 const price={name:'V18 量价版',n:archive.rows.length,right:archive.correct,hits:archive.hits,events:archive.events,net:archive.net}
 const rows=[price,...models.map(r=>({...r,name:names[r.method],net:r.costs[key]}))]
 const headings=['提醒','正确率','捕捉率','误报率','漏报率','净均值 bp']
 return '<table><thead><tr><th>模型</th>'+headings.map(h=>'<th>'+h+'</th>').join('')+'</tr></thead><tbody>'+
  rows.map(r=>{
   const cells=[r.n,pct(r.right/r.n),pct(r.hits/r.events),pct(1-r.hits/r.n),pct(1-r.hits/r.events),signed(r.net)]
   return '<tr><th scope="row">'+r.name+'</th>'+cells.map((v,i)=>
    '<td data-label="'+headings[i]+'" class="'+(i===5?color(r.net):'')+'">'+v+'</td>').join('')+'</tr>'
  }).join('')+'</tbody></table>'
}

function metrics(q){
 const n=q.rows.length
 const items=[
  ['方向正确率',pct(q.correct/n),q.correct+' / '+n+' 条'],
  ['异动捕捉率',pct(q.hits/q.events),q.hits+' / '+q.events+' 次'],
  ['异动误报率',pct(q.falseAlerts.length/n),q.falseAlerts.length+' 条未匹配'],
  ['异动漏报率',pct(q.missed.length/q.events),q.missed.length+' 次未捕捉'],
  ['每条净均值',signed(q.net)+' bp',q.positive+' 条净值为正',color(q.net)]
 ]
 $('metrics').innerHTML=items.map(([title,value,hint,cls])=>'<div>'+title+'<strong class="'+(cls||'')+'">'+value+'</strong><small>'+hint+'</small></div>').join('')
 $('split').innerHTML=[1,-1].map(s=>{
  const a=q.rows.filter(r=>r.s===s)
  if(!a.length)return ''
  const right=a.filter(r=>r.right).length
  return '<span><b class="'+color(s)+'">'+(s>0?'多':'空')+'</b>　'+right+' / '+a.length+' 正确 · '+pct(right/a.length)+'</span>'
 }).join('')
}

export function setupHistory(load){
 let venue='bn',model='Price',tab='history',page=10,book,loading=false
 const venueLabel=()=>venue==='bn'?'币安':'OKX'
 function render(){
  $('historyName').textContent=venueLabel()+' · 历史复盘'
  for(const b of document.querySelectorAll('[data-model]'))pressed(b,b.dataset.model===model)
  for(const b of document.querySelectorAll('[data-tab]')){
   $(b.dataset.tab).hidden=b.dataset.tab!==tab
   pressed(b,b.dataset.tab===tab)
  }
  if(!book)return
  const side=+$('filter').value,delay=+$('delay').value,[fee,slip]=$('cost').value.split('/').map(Number)
  const values=source=>evaluate(book[venue][source],side,delay,fee,slip)
  const q=values(model)
  metrics(q)
  $('more').hidden=true
  if(tab==='evidence'){
   const label=side===1?'多':side===-1?'空':'全部方向'
   const group=book[venue].comparisons[side===1?'long':side===-1?'short':'all']
   $('benchTitle').textContent=venueLabel()+' · '+label+' · 全部模型按相同成本、延迟与 60 分钟终点评价'
   $('bench').innerHTML=table(group,[delay,fee,slip].join('/'),values('Price'))
   return
  }
  if(tab==='history'){
   const filter=$('outcome').value
   const selected=filter==='hits'?q.rows.filter(r=>r.hit):q[filter]
   $('count').textContent='共 '+selected.length+' 条 · 北京时间'
   $('rows').innerHTML=selected.slice(0,page).map(r=>detail(r,delay)).join('')
   $('more').hidden=page>=selected.length
  }else{
   const groups=new Map()
   for(const e of q.missed)groups.set(e.reason,(groups.get(e.reason)||0)+1)
   const ordered=[...groups].sort((a,b)=>b[1]-a[1])
   const cause=$('cause').value
   $('cause').replaceChildren(new Option('全部原因',''),...ordered.map(([id])=>new Option(reasonText[id],id)))
   if(groups.has(cause))$('cause').value=cause
   const missed=q.missed.filter(e=>!$('cause').value||e.reason===$('cause').value)
   $('missCount').textContent='显示 '+missed.length+' / '+q.missed.length+' 次漏报'
   $('breakdown').innerHTML=ordered.map(([reason,count])=>
    '<div><span>'+reasonText[reason]+'</span><meter max="'+q.missed.length+'" value="'+count+'"></meter><b>'+count+' 次</b></div>').join('')
   $('lost').innerHTML=missed.slice(0,page).map(missRow).join('')
   $('more').hidden=page>=missed.length
  }
 }
 function reset(){page=10;render()}
 for(const id of ['filter','cost','delay','outcome','cause'])$(id).onchange=reset
 for(const b of document.querySelectorAll('[data-model]'))b.onclick=()=>{model=b.dataset.model;reset()}
 for(const b of document.querySelectorAll('[data-tab]'))b.onclick=()=>{tab=b.dataset.tab;reset()}
 $('more').onclick=()=>{page+=20;render()}
 async function retry(){
  if(loading||book)return
  loading=true
  $('archiveStatus').textContent='加载历史数据…'
  try{
   book=prepare(...await Promise.all([load('archive.json'),load('review.json')]))
   render()
   $('archiveStatus').hidden=true
   $('review').hidden=false
  }catch{
   book=null
   $('archiveStatus').textContent='历史归档未通过核验，请点击顶部刷新重试。'
  }finally{loading=false}
 }
 retry()
 return {switchVenue:k=>{if(k!==venue){venue=k;reset()}},retry}
}
