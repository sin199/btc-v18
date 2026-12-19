;(()=>{
const {F,stamp,events,bySide,outcome,summarize}=Compare
const $=id=>document.getElementById(id)
const fmt=n=>n.toLocaleString('en-US',{minimumFractionDigits:1,maximumFractionDigits:1})
const signed=n=>(n>0?'+':'')+fmt(n)
const hh=t=>stamp(t).slice(-5)
const esc=s=>String(s).replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('>','&gt;')
const names=['V15','V16','V17'],tasks=['盘中','趋势','复核']
const icon=(s,plus=false)=>`<span class="direction" data-dir="${s}">${s?`<em>${s>0?'↗':'↘'}</em>`:''}${plus&&s?'偏':''}${bySide(s)}</span>`
const model=j=>`<span class="model"><b>${names[j]}</b><small>${tasks[j]}</small></span>`
const archive=bundle.frames.map(row=>Object.fromEntries(bundle.keys.map((k,i)=>
  [k,k==='orig'||k==='plus'?row[i].map(n=>bundle.dict[n]):row[i]])))
const warm=archive.shift()
const historyBook={rows:archive,prices:bundle.prices}
const STORE='btc.plus.v1.bn.closed.calls'
let memory=false
function readBook(){
  try{
    const book=JSON.parse(localStorage.getItem(STORE)||'{"rows":[],"prices":[]}')
    if(!Array.isArray(book.rows)||!Array.isArray(book.prices)||book.rows.length>8642||
       book.rows.some((r,i)=>![r.a,r.b].every(a=>a.length===3&&a.every(s=>[-1,0,1].includes(s)))||
        !Array.isArray(r.orig)||!Array.isArray(r.plus)||!Number.isSafeInteger(r.t)||r.t%F||
        r.t<=book.rows[i-1]?.t||!Number.isFinite(r.c))||
       book.prices.some(([t,c])=>!Number.isSafeInteger(t)||!Number.isFinite(c)||c<=0))throw Error()
    return book
  }catch{memory=true;return {rows:[],prices:[]}}
}
let book=readBook()
let mode='past',period=4,horizon=60,side=0,focus=1,filter=-1,page=0,idx=archive.length-1
let active,prices,asof,logs=[],shown=[],selected,prevIdx,nextIdx
let request=0,timer,offset=0,verified=0,lastQuote=null,connecting=false
function pressed(node,b){node.setAttribute('aria-pressed',String(b))}
function setGroup(id,fn){
  const items=$(id).querySelectorAll('button')
  items.forEach(el=>el.onclick=()=>{
    items.forEach(b=>pressed(b,b===el))
    fn(+el.dataset.value)
  })
}
const diff=r=>r.a.some((s,i)=>s!==r.b[i])
function divergence(i,d){
  const key=r=>r.a.map((s,j)=>s===r.b[j]?'':s+'/'+r.b[j]).join('|')
  const initial=key(archive[i])
  for(let j=i+d;j>=0&&j<archive.length;j+=d){
    if(!diff(archive[j]))continue
    if(key(archive[j])!==initial || !diff(archive[j-d]) || key(archive[j-d])!==initial)return j
  }
  return -1
}
function paintChart(){
  if(!selected||$('workspace').hidden)return
  const svg=$('line'),w=svg.clientWidth,h=svg.clientHeight
  if(!w||!h)return
  const series=active.prices.filter(([t])=>t<=selected.t && t>=selected.t-period*3600000)
  const values=series.map(x=>x[1]),high=Math.max(...values),low=Math.min(...values)
  const range=high-low||1,mid=(high+low)/2
  const small=w<400,left=3,right=w-(small?58:66),base=h-25
  const x=i=>left+(right-left)*i/Math.max(1,series.length-1)
  const y=p=>10+(base-15)*(high-p)/range
  const pct=100*(selected.c/values[0]-1)
  const color=pct>=0?'#4adbb7':'#ff8294'
  $('pct').style.color=color
  $('pct').textContent=(pct>=0?'+':'')+pct.toFixed(2)+'%'
  const path=values.map((v,i)=>(i?'L':'M')+x(i).toFixed(1)+' '+y(v).toFixed(1)).join(' ')
  const grid=[high,mid,low].map(p=>
    `<path d="M${left} ${y(p)}H${right}" stroke="#34455b" stroke-dasharray="3 5"/><text x="${w-1}" y="${y(p)+4}" text-anchor="end">${fmt(p)}</text>`).join('')
  const times=[0,1,2,3].map(i=>{
    const n=Math.round(i*(series.length-1)/3)
    return `<text x="${x(n)}" y="${h-3}" text-anchor="${i===0?'start':i===3?'end':'middle'}">${hh(series[n][0])}</text>`
  }).join('')
  svg.innerHTML=`<defs><linearGradient id="shade" x1="0" y1="0" x2="0" y2="1"><stop stop-color="${color}" stop-opacity=".28"/><stop offset="1" stop-color="${color}" stop-opacity=".01"/></linearGradient></defs>
    <g font-size="${small?10.5:12}" fill="#9badc4">${grid}${times}</g>
    <path d="${path} L${right} ${base} H${left}Z" fill="url(#shade)"/>
    <path d="${path}" stroke="${color}" stroke-width="2.3" fill="none" stroke-linejoin="round" stroke-linecap="round"/>
    <circle cx="${right}" cy="${y(selected.c)}" r="8" fill="${color}" opacity=".14"/><circle cx="${right}" cy="${y(selected.c)}" r="3.8" fill="${color}"/>`
}
function describe(){
  const r=selected
  const evidence=[
    `小时 ADX ${r.adx.toFixed(1)}　均价 ${fmt(r.avg)}　15 分钟量差 ${signed(r.delta)} BTC`,
    `${hh(r.t-r.t%(3*F))} 复核　4 小时 ADX ${r.strength.toFixed(1)}　日线${r.day==null?'未就绪':bySide(r.day)}`,
    `${r.review?'V17.1 跟踪期':'无有效期内触发'}　5 分钟主动量差占比 ${signed(r.ofi)}%`
  ]
  const extra=[
    '候选须量价同向，震荡时另需扫回',
    ['小时价格与主动量未同向','小时价格与两市主动量同向','15 分钟突破或回测获支持','沿用原版跟踪方向'][r.stage],
    r.review?'触线风险偏高时暂停':'独立观察，不代表原版复核通过'
  ]
  $('insight').innerHTML=`<p><b>原版</b>${esc(r.orig[focus])}</p><p><b>增强</b>${esc(r.plus[focus])} · ${extra[focus]}</p><small>${evidence[focus]}</small>`
  Array.from($('signals').children).forEach((btn,j)=>pressed(btn,j===focus))
}
function paintSignals(){
  const r=selected
  const count=r.a.filter((s,j)=>s!==r.b[j]).length
  $('different').textContent=count?count+' 项分歧':'方向一致'
  $('signals').innerHTML=names.map((n,j)=>`<button aria-label="${n} 原版${bySide(r.a[j])}，增强版${bySide(r.b[j])}，查看依据" class="matrix">${model(j)}${icon(r.a[j])}${icon(r.b[j],true)}</button>`).join('')
  Array.from($('signals').children).forEach((button,j)=>button.onclick=()=>{focus=j;describe()})
  describe()
}
function show(i){
  const past=mode==='past'
  if(past){
    idx=Math.max(0,Math.min(archive.length-1,i))
    $('seek').value=idx
    $('seek').setAttribute('aria-valuetext',stamp(archive[idx].t))
    $('prev').disabled=idx===0
    $('next').disabled=$('end').disabled=idx===archive.length-1
    prevIdx=divergence(idx,-1);nextIdx=divergence(idx,1)
    $('back').disabled=prevIdx<0;$('forward').disabled=nextIdx<0
  }
  selected=past?archive[idx]:active.rows.at(-1)
  $('state').textContent=(past?'回放 · 2026-':'已核验 · ')+stamp(selected.t)+' 收盘'
  $('state').dataset.status=past?'past':'live'
  $('where').textContent='北京时间'
  $('price').textContent=fmt(selected.c)
  $('asset').textContent='5 分钟收盘价'
  paintChart();paintSignals()
}
function paintScores(){
  const scores=summarize(logs,prices,asof,horizon,side)
  const cell=v=>`<div class="cell"><strong>${v.n===1?'仅 1 次':v.n?(v.hit*100/v.n).toFixed(1)+'%':'—'}</strong><small>${v.hit} / ${v.n}${v.pending?`<span>待 ${v.pending}</span>`:''}${v.missing?`<span>缺 ${v.missing}</span>`:''}</small></div>`
  $('scoreRows').innerHTML=scores.map((s,j)=>`<div class="matrix scoreRow">${model(j)}${cell(s.a)}${cell(s.b)}</div>`).join('')
  const extra=summarize(logs.filter(e=>e.b&&!e.row.a[e.j]),prices,asof,horizon,side)
  $('additions').innerHTML=extra.map(({b},j)=>`<span>${names[j]} <b>${b.hit} / ${b.n}</b>${b.pending?`<small>待 ${b.pending}</small>`:''}</span>`).join('')
  $('period').textContent=mode==='past'?'完整七天 · 12/12 — 12/19':'本机实测 · '+active.rows.length+' 次复核'
  $('note').textContent='命中数 / 已核对数。延迟 5 分钟，同向连续出现只记一次。'+
    (mode==='past'?'统计覆盖全部回放，不随滑杆截断。':'断档后按本机首见重新计数。')+'两版样本不同，少量命中不能证明更准。'
  page=0;paintLog()
}
function shortResult(e,k){
  const s=e[k]
  if(!s)return '—'
  const o=outcome(prices,asof,e.t,horizon,s)
  return `${icon(s)} <span>${o.status}</span>`
}
function details(e){
  const reason=(k,label,field)=>e[k]?`<p>${label} · ${esc(e.row[field][e.j])}</p>`:''
  const o=outcome(prices,asof,e.t,horizon,e.a||e.b)
  const price=o.x?`${hh(e.t+F)} 收盘 ${fmt(o.x)} → ${hh(o.end)} 收盘 ${fmt(o.y)}（${o.pct>0?'+':''}${o.pct.toFixed(2)}%）`:
    o.status==='缺价'?'缺少用于复核的价格，未计分':'待 '+stamp(o.end)+' 收盘核对'
  return reason('a','原版','orig')+reason('b','增强','plus')+
   `<p>${price}</p>`+(e.row.seen?`<p>本机记录于 ${stamp(e.row.seen)}${e.first?' · 首见':''}</p>`:'')+
   (mode==='past'?`<button data-jump="${e.t}" data-model="${e.j}">查看当时判断 ↗</button>`:'')
}
function paintLog(){
  if(!active)return
  const only=$('diffOnly').checked
  shown=logs.filter(e=>(filter<0||e.j===filter)&&(!only||e.row.a[e.j]!==e.row.b[e.j])&&(!side||e.a===side||e.b===side)).reverse()
  const size=6,pages=Math.max(1,Math.ceil(shown.length/size))
  page=Math.min(Math.max(0,page),pages-1)
  $('log').innerHTML=shown.slice(page*size,page*size+size).map(e=>`<details>
    <summary><span>${stamp(e.t)}</span><span>${names[e.j]}</span><span>${shortResult(e,'a')}</span><span>${shortResult(e,'b')}</span></summary>
    <div>${details(e)}</div></details>`).join('')||'<p class="empty">这组筛选条件下暂无新方向段。</p>'
  $('log').querySelectorAll('button').forEach(el=>el.onclick=()=>{
    focus=+el.dataset.model;show(archive.findIndex(r=>r.t===+el.dataset.jump))
    window.scrollTo({top:0,behavior:'smooth'})
  })
  $('page').textContent=`${page+1} / ${pages} · ${shown.length} 条`
  $('older').disabled=page===0;$('newer').disabled=page===pages-1
  $('download').disabled=!shown.length
}
function exportCSV(){
  const data=[['北京时间','模型','原版新方向','增强新方向','增强独有且原版观望','基准价','30分价','45分价','60分价','原30','原45','原60','增强30','增强45','增强60','来源','本机记录时间']]
  for(const e of shown){
    const horizons=[30,45,60]
    const full=t=>new Date(t+28800000).toISOString().slice(0,19).replace('T',' ')
    data.push([full(e.t),names[e.j],e.a?bySide(e.a):'',e.b?bySide(e.b):'',e.b&&!e.row.a[e.j]?'是':'否',
      ...[5,35,50,65].map(m=>prices.get(e.t+m*60000)??''),
      ...[e.a,e.b].flatMap(s=>horizons.map(m=>s?outcome(prices,asof,e.t,m,s).status:'')),
      mode==='past'?'归档回放':'本机实测',e.row.seen?full(e.row.seen):''])
  }
  const file=new Blob(['\ufeff',data.map(a=>a.join(',')).join('\r\n')],{type:'text/csv;charset=utf-8'})
  const a=document.createElement('a');a.href=URL.createObjectURL(file)
  a.download='BTC-Plus-'+mode+'-'+asof+'.csv';a.click()
  setTimeout(()=>URL.revokeObjectURL(a.href),3000)
}
function paint(){
  active=mode==='past'?historyBook:book
  prices=new Map(active.prices)
  asof=active.rows.at(-1).t
  logs=events(active.rows,mode==='past'?warm:null)
  $('workspace').hidden=false;$('notice').hidden=true
  $('timeline').hidden=mode!=='past';$('tick').hidden=mode==='past'
  show(idx);paintScores()
}
function pause(error){
  selected=null
  $('workspace').hidden=true
  $('signals').replaceChildren()
  $('insight').replaceChildren()
  $('price').textContent='—'
  $('state').dataset.status=error?'bad':'past'
  $('state').textContent=error?'实时核验暂停':'正在核对币安收盘数据'
  $('notice').hidden=false
  $('notice').replaceChildren()
  const p=document.createElement('p')
  p.textContent=error?error+'。已停止展示当前方向。可切换回放，或稍后重试。':
    '正在读取公开的永续、现货、指数和标记价格。首次加载可能需要十几秒。'
  $('notice').append(p)
  if(error){
    const retry=document.createElement('button')
    retry.textContent='重试';retry.onclick=refresh;$('notice').append(retry)
  }
}
async function refresh(){
  if(mode!=='live'||document.hidden||connecting)return
  const id=++request
  clearTimeout(timer)
  connecting=true
  pause('')
  try{
    const sample=await Engines.live()
    if(id!==request||mode!=='live'||document.hidden)return
    offset=sample.offset
    if(Date.now()+offset>=sample.row.t+F)throw Error('跨越收盘，重新核验')
    book=Compare.append(book,sample)
    if(!memory)try{localStorage.setItem(STORE,JSON.stringify(book))}catch{memory=true}
    verified=sample.at;lastQuote=sample.quote
    paint()
    $('nextTime').textContent='下次收盘 '+hh(asof+F)
    $('storage').textContent='成交核验 '+hh(lastQuote.at)+' · '+fmt(lastQuote.price)+' USDT · '+(memory?'仅本页暂存':'本机已记录')
    timer=setTimeout(refresh,Math.max(1500,asof+F+2400-Date.now()-offset))
  }catch(e){
    if(id!==request||mode!=='live')return
    pause(e.message||'未能连接公开行情')
    timer=setTimeout(refresh,/429|418/.test(e.message)?120000:30000)
  }finally{
    if(id===request)connecting=false
  }
}
function switchMode(next){
  clearTimeout(timer);request++;connecting=false
  mode=next;verified=0
  pressed($('past'),mode==='past')
  pressed($('live'),mode==='live')
  if(mode==='past')paint()
  else refresh()
}
$('past').onclick=()=>switchMode('past')
$('live').onclick=()=>{if(!connecting)switchMode('live')}
$('refresh').onclick=refresh
$('seek').max=archive.length-1
$('seek').oninput=()=>show(+$('seek').value)
$('prev').onclick=()=>show(idx-1)
$('next').onclick=()=>show(idx+1)
$('end').onclick=()=>show(archive.length-1)
$('back').onclick=()=>show(prevIdx)
$('forward').onclick=()=>show(nextIdx)
setGroup('ranges',v=>{period=v;paintChart()})
setGroup('horizons',v=>{horizon=v;paintScores()})
setGroup('side',v=>{side=v;paintScores()})
setGroup('models',v=>{filter=v;page=0;paintLog()})
$('diffOnly').onchange=()=>{page=0;paintLog()}
$('older').onclick=()=>{page--;paintLog()}
$('newer').onclick=()=>{page++;paintLog()}
$('download').onclick=exportCSV
document.addEventListener('visibilitychange',()=>{
  if(mode!=='live')return
  if(document.hidden){clearTimeout(timer);request++;connecting=false;pause('')}
  else refresh()
})
window.addEventListener('online',refresh)
window.addEventListener('offline',()=>{
  if(mode!=='live')return
  clearTimeout(timer);request++;connecting=false;pause('网络不可用')
})
window.addEventListener('pageshow',e=>{if(e.persisted&&mode==='live')switchMode('live')})
setInterval(()=>{
  if(mode==='live'&&selected&&(Date.now()+offset>=asof+F||Date.now()+offset<verified-1000)){
    pause('')
    clearTimeout(timer);timer=setTimeout(refresh,2300)
  }
},500)
new ResizeObserver(paintChart).observe($('line'))
paint()
})()
