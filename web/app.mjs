import {classify,check,F} from './engine.mjs'
import {request,snapshot,tick,Tape} from './market.mjs'
const $=id=>document.getElementById(id),show=(id,s)=>$(id).textContent=s
const money=n=>n.toLocaleString('en-US',{minimumFractionDigits:1,maximumFractionDigits:1})
const time=t=>new Date(t+28800000).toISOString().slice(5,19).replace('T',' ')
const hm=t=>time(t).slice(6,11),pct=v=>(100*v).toFixed(2)+'%'
const load=async file=>{const r=await fetch(file,{cache:'no-cache'});check(r.ok,'模型或归档未加载');return r.json()}
let venue='bn',mode='price',period=48,seq=0,page=10,archive=[],snap=null,disconnected=false,loading=false,model=null,socket,interval,reconnect,epoch=0,tape=new Tape()
const last={},key=()=>['V18-R15',venue,mode,model?.start].join('.')
function remember(value){
 const k=key()
 try{if(value)localStorage.setItem(k,String(value));else last[k]=Math.max(last[k]||0,Number(localStorage.getItem(k))||0)}catch{}
 if(value)last[k]=value
 return last[k]||0
}
function draw(){
 const data=snap?.bars.slice(-period)||[]
 $('empty').hidden=!!data.length;$('chart').innerHTML=''
 if(!data.length){show('low','—');show('high','—');show('change','');return}
 const l=Math.min(...data.map(x=>x[3])),h=Math.max(...data.map(x=>x[2]))
 show('low',money(l));show('high',money(h))
 const r=data.at(-1)[4]/data[0][1]-1,c=r>=0?'#47d9ad':'#ff8187'
 show('change',(r>0?'+':'')+pct(r));$('change').style.color=c
 const values=data.map((x,i)=>[2+i*346/(data.length-1),116-106*(x[4]-l)/Math.max(.1,h-l)])
 const path='M'+values.join(' L')
 $('chart').innerHTML='<defs><linearGradient x1="0" y1="0" x2="0" y2="1" id="g"><stop stop-color="'+c+'" stop-opacity=".3"/><stop offset="1" stop-color="'+c+'" stop-opacity=".01"/></linearGradient></defs><path d="'+path+' V126 H2 Z" fill="url(#g)"/><path d="'+path+'" fill="none" stroke="'+c+'" stroke-width="2" stroke-linejoin="round"/><circle cx="348" cy="'+values.at(-1)[1]+'" r="3" fill="'+c+'"/>'
}
function out(label,why,side=0){
 show('call',label);$('call').className=side>0?'up':side<0?'dn':'gold';show('why',why)
}
function clearScore(){
 for(const id of ['long','short'])show(id,'—')
 $('lm').value=$('sm').value=0;show('cut','触发门槛 —')
}
function reset(reason){
 snap=null;draw();clearScore();show('quote','—');show('time','未显示旧报价');show('state',reason?'已暂停':'校验中')
 $('state').className='gold';show('close','收盘 —');show('next','复核 —')
 out(reason?'暂停':'校验中',reason||'正在连接交易所')
}
function display(){
 const {end,bars,trade,htf}=snap
 show('quote',money(trade.price));show('time',time(trade.t)+' · 北京时间')
 show('state','报价已核验');$('state').className='up'
 show('close',hm(end)+' 收盘');show('next',hm(end+F)+' 复核')
 draw();clearScore()
 let extra=null
 if(mode==='full'){
  const x=tape.complete(bars)
  if(!x.extra){out('等待',disconnected?'逐笔断流，正在重连':'已核验 '+x.ready+' / 12 根逐笔成交，需连续 1 小时');return}
  extra=x.extra
 }
 const q=classify(model,venue,bars,end,htf,extra,remember())
 if(q.side)remember(end)
 for(const [n,id] of [['long','lm'],['short','sm']]){
  show(n,q[n].toFixed(4));$(id).value=q[n]
 }
 show('cut','触发门槛 '+q.cut.toFixed(4))
 out(q.side>0?'多':q.side<0?'空':'观望',q.side?'模拟已确认 · 收盘 '+money(q.close)+' USDT':q.cooldown?'上次触发后，跳过 6 根收盘':'多空分数未分出达标方向',q.side)
}
function openTape(){
 const e=++epoch
 clearTimeout(reconnect);clearInterval(interval);socket?.close()
 tape=new Tape();disconnected=false
 if(mode!=='full'||document.hidden)return
 const ws=socket=new WebSocket('wss://ws.okx.com/ws/v5/business')
 let latest=Date.now()
 ws.onopen=()=>ws.send(JSON.stringify({op:'subscribe',args:[{channel:'trades-all',instId:'BTC-USDT-SWAP'}]}))
 ws.onmessage=({data})=>{
  if(e!==epoch)return
  try{
   const item=JSON.parse(data)
   check(!item.event||item.event==='subscribe')
   if(!item.data)return
   check(item.arg.channel==='trades-all')
   for(const row of item.data)tape.ingest(row)
   latest=Date.now();disconnected=false
  }catch{ws.close()}
 }
 interval=setInterval(()=>{if(Date.now()-latest>20000)ws.close()},3000)
 ws.onclose=()=>{
  if(e!==epoch)return
  disconnected=true;tape=new Tape();clearInterval(interval)
  if(snap){clearScore();out('等待','逐笔断流，正在重连')}
  reconnect=setTimeout(openTape,10000)
 }
}
let due=0
async function sync(){
 if(loading||document.hidden)return
 loading=true
 const token=seq
 try{
  const m=model||await load(venue+'.json')
  if(token!==seq)return
  model=m
  const data=await snapshot(m)
  if(token!==seq)return
  snap=data;display();due=Date.now()+6500
 }catch(err){
  if(token!==seq)return
  reset((err.name==='TypeError'?'无法连接交易所，可手动切换市场':err.name==='TimeoutError'?'连接超时':err.message)+' · 稍后重试')
  due=Date.now()+18000
 }finally{if(token===seq)loading=false}
}
async function quote(){
 if(!snap||loading)return
 const token=seq
 loading=true
 try{
  const r=await request(venue,'last')
  if(token!==seq||!snap)return
  const q=tick(venue,r,Date.now()+snap.delta)
  check(q.t>=snap.trade.t,'报价时间倒退')
  check(Date.now()+snap.delta<snap.end+F,'等待下一根收盘')
  snap.trade=q;show('quote',money(q.price));show('time',time(q.t)+' · 北京时间');due=Date.now()+6500
 }catch(e){if(token===seq){reset('最新报价待重新核验');due=Date.now()+3000}}
 finally{if(token===seq)loading=false}
}
setInterval(()=>{
 if(document.hidden)return
 if(snap){
  const t=Date.now()+snap.delta
  if(t>=snap.end+F||t-snap.trade.t>=12000){seq++;loading=false;reset('正在重新核验');due=Date.now()+1300}
 }
 if(Date.now()>=due&&!loading)(snap?quote:sync)()
},1000)
function history(){
 const rows=archive.filter(r=>r[0]===venue&&r[1]===(mode==='full'?'R15':'Price'))
 const filter=+$('filter').value,selected=rows.filter(r=>!filter||filter===r[3])
 show('historyName',(venue==='bn'?'币安':'OKX')+' · '+(mode==='full'?'完整模型':'量价版'))
 $('rows').innerHTML=selected.slice(0,page).map(([, ,t,s,close,finish,right,hit,net])=>
  '<details><summary><b class="'+(s>0?'up':'dn')+'">'+(s>0?'多':'空')+'</b><span>'+time(t).slice(0,11)+'</span><strong>'+money(close)+'</strong></summary><p class="note">历史收盘 · '+time(t)+'<br>一小时后 '+money(finish)+' USDT　方向'+(right?'正确':'错误')+'<br>严格提前'+(hit?'命中':'未命中')+'　净变化 '+net.toFixed(2)+' 基点</p></details>').join('')
 $('more').hidden=selected.length<=page
 const groups=archive.filter(r=>r[0]===venue)
 $('bench').innerHTML=['Price','R15'].map(m=>{
  const x=groups.filter(r=>r[1]===m),n=x.length
  if(!n)return ''
  const items=[['提醒总数',n],['多 / 空',x.filter(r=>r[3]>0).length+' / '+x.filter(r=>r[3]<0).length],['1 小时方向正确率',pct(x.filter(r=>r[6]).length/n)],['提前命中 / 全部异动',x.filter(r=>r[7]).length+' / '+(venue==='bn'?256:259)],['每条净均值',(x.reduce((a,r)=>a+r[8],0)/n).toFixed(2)+' 基点']]
  return '<h3>'+(venue==='bn'?'币安':'OKX')+' · '+(m==='Price'?'量价版':'完整模型')+'</h3>'+items.map(([a,b])=>'<div class="stat"><span>'+a+'</span><b>'+b+'</b></div>').join('')
 }).join('')
}
function activate(){
 seq++;model=null;loading=false;reset();page=10
 for(const id of ['bn','okx','price','full']){$(id).classList.toggle('on',id===venue||id===mode);$(id).setAttribute('aria-pressed',String(id===venue||id===mode))}
 show('pair',(venue==='bn'?'币安 BTCUSDT':'OKX BTC-USDT-SWAP')+' · 最新价')
 show('modeText',mode==='full'?'逐笔成交核验 · 请保持页面在前台':venue==='bn'?'币安实时仅量价版 · 完整版可查历史':'量价、指数与标记价格 · 不含逐笔成交')
 $('full').disabled=venue==='bn'
 history();openTape();sync()
}
$('bn').onclick=()=>{venue='bn';mode='price';activate()}
$('okx').onclick=()=>{if(venue!=='okx'){venue='okx';mode='price';activate()}}
for(const id of ['price','full'])$(id).onclick=()=>{if(id!==mode){mode=id;activate()}}
$('refresh').onclick=()=>{if(!loading)sync()}
$('filter').onchange=()=>{page=10;history()};$('more').onclick=()=>{page+=20;history()}
for(const el of document.querySelectorAll('[data-tab]'))el.onclick=()=>{
 for(const b of document.querySelectorAll('[data-tab]')){$(b.dataset.tab).hidden=b!==el;b.classList.toggle('on',el===b)}
}
for(const el of document.querySelectorAll('[data-n]'))el.onclick=()=>{
 period=+el.dataset.n;for(const b of document.querySelectorAll('[data-n]'))b.classList.toggle('on',b===el);draw()
}
document.addEventListener('visibilitychange',()=>{
 seq++;loading=false;reset();openTape();if(!document.hidden)sync()
})
activate()
load('archive.json').then(a=>{archive=a;history()}).catch(()=>show('rows','归档加载失败，请刷新页面'))
