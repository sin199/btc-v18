const $=id=>document.getElementById(id),money=x=>Number(x).toLocaleString('en-US',{minimumFractionDigits:1,maximumFractionDigits:1}),
 stamp=t=>bj(t).slice(5,16),hm=t=>bj(t).slice(11,16),tone=s=>s>0?'up':s<0?'down':'watch',
 fact=(k,v)=>'<div class="fact"><span>'+k+'</span><b>'+v+'</b></div>',put=(id,v)=>{$(id).textContent=v};
const samples=[];
let source='direct',data=null,period=4,skew=0,busy=false,serial=0,lastCut=0,lastTrade=0,timer=0,nextCut=0;
const now=()=>Date.now()+skew;
async function readOKX(key){
 const direct='https://www.okx.com/api/v5/'+(historyPath(key)||endpoint(key));
 const get=async url=>{
  const controller=new AbortController(),t=setTimeout(()=>controller.abort(),5500);
  try{
   const res=await fetch(url,{signal:controller.signal,cache:'no-store',credentials:url===direct?'omit':'same-origin'});
   if(!res.ok)throw Error('HTTP '+res.status);
   const z=await res.json();must(z.code==='0'&&Array.isArray(z.data)&&z.data.length>0,'行情接口异常');return z.data
  }finally{clearTimeout(t)}
 };
 if(source==='relay')return get('/okx/'+key);
 try{return await get(direct)}catch(e){
  if(/^HTTP (403|451|429)/.test(e.message))throw e;
  source='relay';return get('/okx/'+key)
 }
}
function inspect(z,from=z.xs.length-72){
 const {xs,hs,cut}=z,hh=trends(hs,hs.length),all=tape14(xs,hh,from-6,MODEL),last=all.at(-1),rows=[],warnings=[];
 for(let i=from;i<xs.length;i++){
  const a=all[i],b=xs[i];
  if(a.radar&&!a.call&&!all.slice(i-6,i).some(v=>v.call)){
   let lead=0;
   for(let j=i+1;j<=i+6&&j<xs.length;j++)if(episode(xs,j)===a.radar&&crossed(xs,i,j,a.radar)){lead=5*(j-i);break}
   warnings.unshift({t:a.t,due:a.t+6*F,s:a.radar,price:b.c,lead,seen:cut>=a.t+6*F})
  }
  if(!a.call)continue;
  const s=a.call,{limit,band}=levels(b,a,.1,s),finish=xs[i+6]?.c;
  const risk=monitor(xs,i,xs.length-1,s,limit,j=>all[j].raw);
  rows.unshift({t:a.t,due:a.t+6*F,s,why:a.why,price:b.c,limit,band,finish,...risk})
 }
 const r=rows[0],active=r&&r.due>cut&&!r.lost?r:null;
 const hourly=hh.get(Math.floor(cut/H)*H);
 const w=warnings[0],watch=w&&w.due>cut&&!w.lead&&(!r||w.t>r.t)?w:null;
 return {last,rows,active,hourly,watch,warnings}
}
function price(){
 const {xs,q}=data,points=xs.slice(-period*12-1),base=points[0].c,diff=q.price/base-1;
 put('quote',money(q.price));put('last','成交于 '+bj(q.at).slice(5)+' · 北京时间');
 put('delta',period+'h  '+(diff>=0?'+':'')+(100*diff).toFixed(2)+'%');$('delta').className='delta '+tone(diff);
 const values=[...points.map(b=>b.c),q.price],hi=Math.max(...values),lo=Math.min(...values);
 const p=values.map((v,i)=>[(5+i*340/(values.length-1)).toFixed(1),(95-(v-lo)*77/(hi-lo||1)).toFixed(1)]);
 const color=diff>=0?'#53dfb1':'#ff818d';
 const line='M'+p.map(a=>a.join(',')).join(' L'),y=p.at(-1)[1];
 $('plot').innerHTML='<defs><linearGradient id="fade" x2="0" y2="1"><stop stop-color="'+color+'" stop-opacity=".25"/><stop offset="1" stop-color="'+color+'" stop-opacity="0"/></linearGradient></defs>'+
  '<path stroke="#2e3c4d" fill="none" stroke-dasharray="3 5" d="M5 18H345 M5 56H345 M5 95H345"/>'+
  '<path d="'+line+' L345,112 H5 Z" fill="url(#fade)"/><path d="'+line+'" fill="none" stroke="'+color+'" stroke-width="2" stroke-linejoin="round" vector-effect="non-scaling-stroke"/>'+
  '<circle cx="345" cy="'+y+'" r="7" opacity=".17" fill="'+color+'"/><circle cx="345" cy="'+y+'" r="3.6" fill="'+color+'"/>';
 put('rangeLabel',hm(points[0].t+F)+' – '+hm(q.at)+' · 北京时间');
}
function record(r){
 const finished=r.finish!=null;
 const state=finished?resultLabel(r)+(r.lost?' · 曾失效':''):r.lost?'已失效 · 待结算':r.reverse?'反转预警':r.fade?'动能衰减':'已确认';
 return '<details data-id="'+r.t+'"><summary><span class="chip '+tone(r.s)+'">'+side(r.s)+'</span><span>'+stamp(r.t)+'<small>'+r.why+'</small></span><span>'+money(r.price)+'<small>'+state+'</small></span></summary><div class="facts">'+
  fact('触发收盘价',money(r.price)+' USDT')+fact('波动参考',r.band.map(money).join(' – '))+fact('失效条件','5 分钟收盘 '+(r.s>0?'≤ ':'≥ ')+money(r.limit))+(r.fade?fact('动能衰减',stamp(r.fade)):'')+(r.reverse?fact('反转预警',stamp(r.reverse)):'')+(r.lost?fact('首次失效',stamp(r.lost)):'')+fact('到期时间',stamp(r.due))+(finished?fact('到期收盘价',money(r.finish))+fact('到期方向',r.s*(r.finish-r.price)>0?'同向':r.finish===r.price?'持平':'反向'):'')+'</div></details>'
}
function watchRecord(w){
 return '<details data-id="w'+w.t+'"><summary><span class="chip radar">警</span><span>'+stamp(w.t)+'<small>'+(w.s>0?'上行':'下行')+'启动预警</small></span><span>'+money(w.price)+'<small>'+(w.lead?'提前 '+w.lead+' 分钟':w.seen?'未达标':'观察中')+'</small></span></summary><div class="facts">'+fact('观察截至',stamp(w.due))+fact('达标条件','1 小时异动且再走 0.20%')+'</div></details>'
}
function show(){
 const {xs,cut,info:{rows,active:r,last,hourly:h,watch,warnings}}=data,latest=rows[0],b=xs.at(-1);
 const lost=latest?.lost&&latest.due>=cut;
 const dedup=last.s&&!last.call;
 const why=last.why==='方向与延迟幅度不一致'?'方向和幅度判断不一致':last.why==='逆势未确认'?'逆势反转尚未确认':last.why;
 const special=r&&(r.reverse||r.fade);
 $('signal').dataset.tone=special?'watch':tone(r?.s||0);put('direction',r?side(r.s):'观望');
 put('badge',r?(r.reverse?'反转预警':r.fade?'动能衰减':'已确认'):watch?'启动预警':lost?'已失效':'等待确认');
 put('reason',r?((special?'原信号仍未失效':r.why)+' · '+hm(r.t)+' 至 '+hm(r.due)):watch?(watch.s>0?'上行':'下行')+'异动风险，尚未确认方向':lost?hm(latest.lost)+' 触及失效线，等待新信号':dedup?'近期有候选，等待新信号':why);
 $('plan').innerHTML=r?fact('触发收盘价',money(r.price)+' USDT')+fact('30 分钟波动参考',r.band.map(money).join(' – '))+fact('锚定均价',money(r.average))+fact('5 分钟收盘失效',(r.s>0?'≤ ':'≥ ')+money(r.limit)):fact('最近收盘 · '+hm(cut),money(b.c)+' USDT')+(watch?fact('预警观察期',hm(watch.t)+' 至 '+hm(watch.due)):'');
 const review=cut+F+15000;put('review',hm(review)+' 收盘后复核');nextCut=review;
 put('total',rows.length+' 次方向 · '+warnings.length+' 次预警');
 const old=new Set(Array.from(document.querySelectorAll('#records details[open]')).map(el=>el.dataset.id));
 const list=rows.concat(warnings).sort((a,b)=>b.t-a.t);
 $('records').innerHTML=list.length?list.map(r=>r.band?record(r):watchRecord(r)).join(''):'<p>近 6 小时没有符合条件的新信号。</p>';
 document.querySelectorAll('#records details').forEach(el=>el.open=old.has(el.dataset.id));
 const flow=orderFlow(data);
 put('metricVol',b.rvol.toFixed(2)+'×');put('metricOfi',flow.ofi);put('metricTrend',h.s===1?'偏多':h.s===-1?'偏空':'中性');
 $('metricOfi').className=data.ofi===null?'idle':tone(data.ofi);
 $('metricTrend').className=tone(h.s);
 $('details').innerHTML=fact('5 分钟收盘',stamp(cut))+fact('永续收盘价',money(b.c))+fact('指数收盘价',money(b.index))+fact('标记收盘价',money(b.mark))+fact('1 小时趋势 · '+hm(h.t),h.s===1?'偏多':h.s===-1?'偏空':'中性')+fact('小时 ADX',h.adx.toFixed(1))+fact('方向分数绝对值',Math.abs(last.z).toFixed(3)+' / 门槛 '+MODEL.cut.toFixed(2))+fact('本根判断',last.call?'新信号 · '+side(last.call):dedup?'冷却中':why)+fact('主动量差比',flow.ofi)+fact('盘口采样',data.book?bj(data.book.t).slice(11):'未核验')+fact('十档买量',flow.bid)+fact('十档卖量',flow.ask)+fact('买卖价差',flow.spread);
 price();updateTimer()
}
function updateTimer(){
 if(!data||!nextCut)return;
 const sec=Math.max(0,Math.ceil((nextCut-now())/1000));
 const n=q=>String(q).padStart(2,'0');
 put('countdown',sec?n(Math.floor(sec/60))+':'+n(sec%60):'核对中');
}
function clearView(waiting,why){
 data=null;nextCut=0;pauseDay(waiting);put('quote','—');put('delta','—');put('last','等待核验最新成交');$('plot').replaceChildren();put('rangeLabel','等待行情');
 $('signal').dataset.tone='idle';put('badge',waiting?'待确认':'数据不可用');put('direction',waiting?'复核中':'暂停');
 put('reason',why);$('plan').replaceChildren();put('review','5 分钟收盘确认');put('countdown','—');
 put('connection',waiting?'连接中':'已暂停');$('connection').className=waiting?'muted':'down';put('total','—');for(const id of ['metricTrend','metricOfi','metricVol'])put(id,'—');
 put('records','等待有效行情');put('details','等待有效行情');
 $('warning').hidden=waiting;if(!waiting)put('warning','无法核验 OKX 行情，已清除旧信号。稍后自动重试。')
}
function later(delay){
 clearTimeout(timer);
 if(!document.hidden)timer=setTimeout(()=>sync(false),delay)
}
async function sync(force){
 if(busy||document.hidden)return;
 const id=++serial;busy=true;clearTimeout(timer);$('refresh').disabled=true;
 try{
  if(force||!data||now()>=data.cut+F||((data.ofi===null||!data.book)&&now()-data.at>30000)){
   if(!data)source='direct';
   const z=await snapshot();
   if(id!==serial)return;
   must(z.cut>=lastCut&&z.q.at>=lastTrade,'行情时间倒退');
   bookChanges(z,samples);const info=inspect(z);
   skew=z.at-Date.now();data={...z,info};lastCut=z.cut;lastTrade=z.q.at;show();refreshDay(data,true)
  }else{
   const t=(await readOKX('trade'))[0];if(id!==serial)return;
   must(t.instId===MARKET,'市场不符');
   const q={at:parseTime(t.ts),price:positive(t.px)};
   if(now()>=data.cut+F){clearView(true,'正在核对最新收盘');later(800);return}
   must(q.at>=lastTrade,'成交时间倒退');validateSnap({...data,q,at:now()});
   data.q=q;lastTrade=q.at;price()
  }
  $('warning').hidden=true;put('connection','已连接');$('connection').className='up';
  later(Math.min(6500,Math.max(500,data.cut+F-now()+25)))
 }catch(e){
  if(id!==serial)return;
  const near=now()%F<15500;
  const msg=/^HTTP \d+|时间|过期|不一致|账户|收盘|校时|周期|冲突|异常|字段|行情/.test(e.message)?e.message:'行情连接失败';
  clearView(near,near?'等待 OKX 确认最新收盘':msg);later(near?2600:15000)
 }finally{if(id===serial){busy=false;$('refresh').disabled=false}}
}
$('refresh').onclick=()=>sync(true);
bindDayControls();
document.querySelectorAll('[data-h]').forEach(el=>el.onclick=()=>{
 period=Number(el.dataset.h);document.querySelectorAll('[data-h]').forEach(b=>b.classList.toggle('on',b===el));if(data)price()
});
document.querySelectorAll('[data-tab]').forEach(el=>el.onclick=()=>{
 document.querySelectorAll('[data-tab]').forEach(b=>{b.classList.toggle('selected',b===el);$(b.dataset.tab).hidden=b!==el})
});
function restart(){
 ++serial;busy=false;clearTimeout(timer);clearView(true,'正在核对最新收盘');if(!document.hidden)sync(true)
}
document.addEventListener('visibilitychange',restart);
window.addEventListener('pageshow',e=>{if(e.persisted)restart()});
window.addEventListener('online',restart);
setInterval(()=>{
 if(document.hidden)return;
 if(data&&(now()-data.q.at>=12000||now()>=data.cut+F)){restart();return}
 updateTimer()
},500);
sync(true)
