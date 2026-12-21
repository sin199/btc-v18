;(()=>{
 const {archive,model,scores}=BUNDLE
 const {events,score,append}=RecordGold
 const F=300000,H=12*F
 const $=id=>document.getElementById(id)
 const stamp=t=>new Date(t+8*H).toISOString().slice(5,16).replace('T',' ')
 const hm=t=>stamp(t).slice(-5)
 const money=n=>n.toLocaleString('en-US',{minimumFractionDigits:2,maximumFractionDigits:2})
 const label=s=>s>0?'多':s<0?'空':'观望'
 const names=['盘中判断','趋势跟踪','回调复核']
 const key='gold.xau.v1.observed'
 let memory=false,book={t:0,calls:[],prices:[]}
 try{
   const saved=JSON.parse(localStorage.getItem(key)||'null')
   if(saved&&Array.isArray(saved.calls)&&Array.isArray(saved.prices)&&saved.calls.every(e=>Number.isSafeInteger(e.t)&&[0,1,2].includes(e.j)&&[-1,1].includes(e.s))&&saved.prices.every(p=>Number.isSafeInteger(p[0])&&Number.isFinite(p[1])))book=saved
 }catch{memory=true}
 let tape=archive,frames=Gold.run(tape,model),i=frames.length-1,focus=0,range=4,mins=45,basis=0,side=0,page=0
 let calls=[],marks,cut=0,mode='past',seq=0,timer,refreshAt=0,running=false
 const press=(el,on)=>el.setAttribute('aria-pressed',String(on))
 function group(id,change){
   const btns=Array.from($(id).children)
   btns.forEach(btn=>btn.onclick=()=>{
     btns.forEach(b=>press(b,btn===b));change(+btn.dataset.v)
   })
 }
 function chart(){
   if($('main').hidden)return
   const svg=$('chart'),w=svg.clientWidth,h=svg.clientHeight
   if(!w||!h)return
   const r=frames[i],all=tape.five.filter(b=>b[0]<=r.t)
   let rows=all.slice(-range*12-1)
   for(let j=rows.length-1;j>0;j--)if(rows[j][0]-rows[j-1][0]>F){rows=rows.slice(j);break}
   const hi=Math.max(...rows.map(b=>b[2])),lo=Math.min(...rows.map(b=>b[3]))
   const a=Math.max(...rows.map(b=>b[4])),b=Math.min(...rows.map(b=>b[4]))
   const span=a-b||1,R=w-63,B=h-25
   const x=j=>3+(R-3)*j/Math.max(1,rows.length-1),y=c=>9+(B-12)*(a-c)/span
   const line=rows.map((p,j)=>(j?'L':'M')+x(j).toFixed(1)+' '+y(p[4]).toFixed(1)).join(' ')
   const grid=[a,(a+b)/2,b].map(p=>`<path d="M3 ${y(p)} H${R}" stroke="#48463e" stroke-dasharray="3 5"/><text x="${w-1}" y="${y(p)+4}" text-anchor="end">${money(p)}</text>`).join('')
   const times=[0,1,2,3].map(j=>{const k=Math.round(j*(rows.length-1)/3);return `<text x="${x(k)}" y="${h-3}" text-anchor="${j===0?'start':j===3?'end':'middle'}">${hm(rows[k][0])}</text>`}).join('')
   svg.innerHTML=`<defs><linearGradient id="amber" x1="0" x2="0" y1="0" y2="1"><stop stop-color="#e8b962" stop-opacity=".32"/><stop offset="1" stop-color="#e8b962" stop-opacity=".015"/></linearGradient></defs>
     <g font-size="11.5" fill="#b8b4ab">${grid}${times}</g>
     <path d="${line} L${R} ${B} H3 Z" fill="url(#amber)"/><path d="${line}" stroke="#f2c574" fill="none" stroke-width="2.3" stroke-linejoin="round"/>
     <circle r="8" cx="${R}" cy="${y(r.c)}" fill="#ffd88f" opacity=".14"/><circle r="3.8" cx="${R}" cy="${y(r.c)}" fill="#ffda92"/>`
   const pct=(r.c/rows[0][4]-1)*100
   $('change').className=pct>=0?'up':'down'
   $('change').textContent=(pct>0?'+':'')+pct.toFixed(2)+'%'
   $('highlow').innerHTML=`<span>${(rows.length-1)*5} 分钟内</span><span>高 ${money(hi)}</span><span>低 ${money(lo)}</span>`
 }
 function detail(){
   const r=frames[i]
   for(const [j,node] of Array.from($('models').children).entries())press(node,j===focus)
   const notes=[
     '小时方向 '+label(r.hs)+'　小时 EMA20 '+money(r.ema),
     '4 小时 ADX '+(r.adx??'—')+'　日线 '+(r.ds==null?'预热':label(r.ds))+'　'+(r.trAt?stamp(r.trAt):'')+' 收盘',
     r.due?'原方向 '+label(r.s[0])+'　最晚 '+hm(r.due)+' 结束':'V15 出现方向后，等下一根 5 分钟线收盘再复核。'
   ]
   $('detail').innerHTML=`<p><strong>V${15+focus}</strong>${r.why[focus]}</p><div class="minor">${notes[focus]}${r.s[focus]?'　始于 '+stamp(r.from[focus]):''}</div>`
 }
 const hasCall=r=>r.s.some((s,j)=>s&&r.t===r.from[j])
 function move(step){
   for(let n=i+step;n>=0&&n<frames.length;n+=step)if(hasCall(frames[n]))return n
   return -1
 }
 function show(n){
   i=Math.min(frames.length-1,Math.max(0,n))
   const r=frames[i],online=mode==='live'
   $('main').hidden=false
   $('quoteTitle').textContent=online?'5 分钟收盘价':'回放 · 5 分钟收盘价'
   $('asof').textContent=stamp(r.t)+' · 北京时间'
   $('status').dataset.live=String(online)
   $('status').textContent=online?'已核验收盘':'历史回放'
   $('price').textContent=money(r.c)
   $('online').hidden=!online
   $('timeline').hidden=online
   $('nextTime').textContent='下次收盘 '+hm(r.t+F)
   $('seek').max=frames.length-1;$('seek').value=i
   $('seek').setAttribute('aria-valuetext',stamp(r.t))
   $('before').disabled=move(-1)<0;$('after').disabled=move(1)<0;$('end').disabled=i===frames.length-1
   $('phase').textContent='已收盘 · '+hm(r.t)
   $('models').innerHTML=names.map((name,j)=>`<button><span class="modelTitle"><span class="ver">V${15+j}</span>${name}</span><b data-s="${r.s[j]}" class="call">${label(r.s[j])}</b></button>`).join('')
   Array.from($('models').children).forEach((el,j)=>el.onclick=()=>{focus=j;detail()})
   chart();detail()
 }
 function review(){
   const prices=tape.five.map(b=>[b[0],b[4]])
   marks=new Map(basis===1?book.prices:prices)
   cut=basis===1?book.t:frames.at(-1).t
   const list=basis===1?book.calls:events(frames)
   calls=list.filter(e=>!side||e.s===side).map(e=>({...e,...score(e,marks,cut,mins)})).reverse()
   $('window').textContent=basis===2?'独立检验段 · 2026/09/01 — 11/13':basis===1?
     (memory?'仅本页暂存':'仅本机记录')+(cut?' · 截至 '+stamp(cut):' · 尚无实时记录'):
     stamp(frames[0].t)+' — '+stamp(cut)+' · 完整回放'
   $('scores').innerHTML=names.map((name,j)=>{
     let count=0,n=0,win=0
     if(basis===2){
       const a=scores.find(v=>v[0]===15+j&&v[1]===side&&v[2]===mins)
       if(a)[,,,count,n,win]=a
     }else{
       const hits=calls.filter(e=>e.j===j)
       count=hits.length;n=hits.filter(e=>e.hit!=null).length;win=hits.filter(e=>e.hit).length
     }
     return `<article><label>V${15+j}</label><b>${n?(100*win/n).toFixed(1)+'%':'—'}</b><small>${n?win+' / '+n+' 命中':'暂无结果'}</small><span>${count-n?'未计 '+(count-n)+' 次':count?'共 '+count+' 次':'暂无触发'}</span></article>`
   }).join('')
   $('info').textContent='延迟 5 分钟，比较再过 '+mins+' 分钟的方向。缺价和待到期不计分。'+
     (basis===2?'源自 HistData。样本较少且未计成本，不能作为收益预期。':basis===1?'保持页面打开才能持续记录。':'仅为收盘复算，不能替代实测。')
   $('ledger').hidden=basis===2
   page=0;log()
 }
 function log(){
   const count=Math.max(1,Math.ceil(calls.length/6))
   page=Math.min(count-1,Math.max(0,page))
   $('log').innerHTML=calls.slice(page*6,page*6+6).map(e=>`<details>
     <summary class="cols"><span>${stamp(e.t)}</span><span>V${15+e.j}</span><b data-s="${e.s}">${label(e.s)}</b><span>${e.text}</span></summary>
     <p>${e.a?hm(e.t+F)+' 基准 '+money(e.a)+'　'+hm(e.end)+' 收盘 '+money(e.b):e.text==='缺价'?'期间缺少连续报价，不计入命中率。':'等待 '+stamp(e.end)+' 收盘核对。'}</p>
     ${basis===0?`<button data-t="${e.t}" data-j="${e.j}">回看当时信号</button>`:''}</details>`).join('')||'<p>这里会保留每次新触发，包括判断错误的记录。</p>'
   $('log').querySelectorAll('button').forEach(el=>el.onclick=()=>{
     const t=+el.dataset.t;focus=+el.dataset.j
     switchToPast(frames.findIndex(r=>r.t===t))
     window.scrollTo({top:0,behavior:'smooth'})
   })
   $('page').textContent=(page+1)+' / '+count+' · '+calls.length+' 条'
   $('prev').disabled=page===0;$('next').disabled=page===count-1;$('export').disabled=!calls.length
 }
 $('export').onclick=()=>{
   const csv=[['北京时间','模型','方向','基准价','复核分钟','期末价','方向结果','来源'],...calls.map(e=>[
     new Date(e.t+8*H).toISOString().slice(0,16).replace('T',' '),'V'+(15+e.j),label(e.s),e.a??'',mins,e.b??'',e.text,basis===1?'本机':'回放'])]
   const a=document.createElement('a')
   a.href=URL.createObjectURL(new Blob(['\ufeff'+csv.map(r=>r.join(',')).join('\r\n')],{type:'text/csv;charset=utf-8'}))
   a.download='XAUUSD-'+mins+'m.csv';a.click();setTimeout(()=>URL.revokeObjectURL(a.href),3000)
 }
 function switchToPast(n=frames.length-1){
   clearTimeout(timer);seq++;running=false;mode='past'
   press($('past'),true);press($('live'),false)
   $('warning').hidden=true
   show(n);review()
 }
 function pause(msg,failed=false){
   refreshAt=0
   i=frames.length-1
   const r=frames[i]
   $('main').hidden=false;$('warning').hidden=false
   $('timeline').hidden=true;$('online').hidden=true
   $('quoteTitle').textContent='历史收盘 · 非当前报价'
   $('price').textContent=money(r.c)
   $('asof').textContent=stamp(r.t)+' · 北京时间'
   $('status').dataset.live='false';$('status').textContent=failed?'暂停判断':'核验行情中'
   $('phase').textContent='等待最新收盘'
   $('models').innerHTML=names.map((name,j)=>`<button disabled><span class="modelTitle"><span class="ver">V${15+j}</span>${name}</span><b class="call">暂停</b></button>`).join('')
   $('detail').textContent='图表和复盘可查看。取得最新完整报价后自动恢复判断。'
   chart();review()
   $('warning').textContent=msg
   for(const [txt,fn] of [['查看回放',()=>switchToPast()],['重试',refresh]]){
     if(!failed&&txt==='重试')continue
     const el=document.createElement('button');el.textContent=txt;el.onclick=fn;$('warning').append(' ',el)
   }
 }
 async function refresh(){
   if(running||document.hidden)return
   clearTimeout(timer)
   const id=++seq
   running=true;mode='live'
   press($('live'),true);press($('past'),false)
   pause('正在核对 XAU/USD 收盘数据。')
   try{
     const res=await fetch('/market',{cache:'no-store',credentials:'omit',signal:AbortSignal.timeout(14500)})
     if(!res.ok)throw Error('行情源暂时不可用')
     const data=await res.json()
     if(id!==seq||document.hidden)return
     const now=Date.now()
     if(Math.abs(data.at-now)>90000)throw Error('请核对设备时间')
     Feed.check(data,now)
     const t=data.five.at(-1)[0]
     const current=Gold.run(data,model)
     if(!current.length||current.at(-1).t!==t)throw Error('缺少完整周期')
     if(!Feed.fresh(data,now)||now>=t+F){
       if(t>=frames.at(-1).t){tape=data;frames=current}
       throw Error('休市或报价延迟，最后收盘 '+stamp(t))
     }
     const updated=append(book,current,data,now)
     if(id!==seq)return
     book=updated
     if(!memory)try{localStorage.setItem(key,JSON.stringify(book))}catch{memory=true}
     tape=data;frames=current
     $('warning').hidden=true
     show(current.length-1);review()
     refreshAt=t+F;timer=setTimeout(refresh,Math.max(2500,t+F+12000-Date.now()))
   }catch(e){
     if(id!==seq)return
     const reason=/报价|休市|行情|收盘|时间|周期|核验/.test(e.message)?e.message:'无法连接黄金行情'
     pause(reason+'。不会沿用旧信号。',true)
     timer=setTimeout(refresh,45000)
   }finally{if(id===seq)running=false}
 }
 $('past').onclick=()=>switchToPast()
 $('live').onclick=$('refresh').onclick=refresh
 $('seek').oninput=()=>show(+$('seek').value)
 for(const [id,dir] of [['before',-1],['after',1]])$(id).onclick=()=>{
   const n=move(dir);if(n<0)return
   focus=frames[n].from.indexOf(frames[n].t);show(n)
 }
 $('end').onclick=()=>show(frames.length-1)
 $('prev').onclick=()=>{page--;log()};$('next').onclick=()=>{page++;log()}
 group('range',v=>{range=v;chart()})
 group('horizon',v=>{mins=v;review()})
 group('basis',v=>{basis=v;review()})
 $('side').onchange=()=>{side=+$('side').value;review()}
 document.addEventListener('visibilitychange',()=>{
   if(mode!=='live')return
   if(document.hidden){seq++;clearTimeout(timer);running=false;pause('等待页面恢复。')}
   else refresh()
 })
 window.addEventListener('offline',()=>{if(mode==='live'){seq++;running=false;clearTimeout(timer);pause('网络离线，已停止当前方向。',true)}})
 window.addEventListener('online',()=>{if(mode==='live')refresh()})
 setInterval(()=>{
   if(mode==='live'&&!running&&refreshAt>0&&Date.now()>=refreshAt){
     pause('新一根收盘，等待行情发布。');clearTimeout(timer);timer=setTimeout(refresh,12000)
   }
 },1000)
 new ResizeObserver(chart).observe($('chart'))
 if(location.protocol==='file:'||location.hash==='#replay')switchToPast()
 else refresh()
})()
