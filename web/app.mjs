import {setupHistory} from './history.mjs'
import {plot} from './chart.mjs'
import {classify,check,F} from './engine.mjs'
import {request,snapshot,tick,Tape} from './market.mjs'
const $=id=>document.getElementById(id),show=(id,s)=>$(id).textContent=s
const money=n=>n.toLocaleString('en-US',{minimumFractionDigits:1,maximumFractionDigits:1})
const time=t=>new Date(t+28800000).toISOString().slice(5,19).replace('T',' ')
const hm=t=>time(t).slice(6,11),pct=v=>(100*v).toFixed(2)+'%'
const load=async file=>{const r=await fetch(file,{cache:'no-cache',signal:AbortSignal.timeout(15000)});check(r.ok,'模型或归档未加载');return r.json()}
let venue='bn',mode='price',period=48,seq=0,snap=null,disconnected=false,loading=false,model=null,socket,interval,reconnect,epoch=0,tape=new Tape()
const history=setupHistory(load)
const last={},key=()=>['V18-R15',venue,mode,model?.start].join('.')
function remember(value){
 const k=key()
 try{if(value)localStorage.setItem(k,String(value));else last[k]=Math.max(last[k]||0,Number(localStorage.getItem(k))||0)}catch{}
 if(value)last[k]=value
 return last[k]||0
}
function draw(){
 const data=snap?.bars.slice(-period)||[]
 $('empty').hidden=!!data.length
 plot($('chart'),$('tip'),data,money,hm)
 if(!data.length){
  for(const id of ['low','high','volume'])show(id,'—')
  show('change','')
  return
 }
 show('volume',money(data.reduce((sum,b)=>sum+b[5],0)))
 show('low',money(Math.min(...data.map(x=>x[3]))))
 show('high',money(Math.max(...data.map(x=>x[2]))))
 const r=data.at(-1)[4]/data[0][1]-1
 show('change',period/12+'时 '+(r>0?'+':'')+pct(r))
 $('change').className=r>=0?'up':'dn'
}
new ResizeObserver(draw).observe($('chart'))
function out(label,why,side=0){
 show('call',label);$('call').className=side>0?'up':side<0?'dn':'gold';show('why',why)
}
function clearScore(){
 for(const id of ['long','short'])show(id,'—')
 $('lm').max=$('sm').max=1
 $('lm').value=$('sm').value=0;show('cut','触发门槛 —')
}
function reset(reason){
 snap=null;draw();clearScore();show('quote','—');show('time',reason?'实时行情暂停':'等待交易所时间');show('state',reason?'已暂停':'校验中')
 show('empty',reason?'等待行情重新核验':'等待已收盘行情')
 $('state').className='gold';show('close','收盘 —');show('next','复核 —')
 out(reason?'暂停':'校验中',reason||'正在连接交易所')
}
function display(){
 const {end,bars,trade,htf}=snap
 check(Math.abs(Date.now()+snap.delta-trade.t)<12000,'报价待重新核验')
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
 const scale=Math.max(q.cut,q.long,q.short,.0001)
 for(const id of ['lm','sm'])$(id).max=scale*1.1
 out(q.side>0?'多':q.side<0?'空':'观望',q.side?'模拟已确认 · 收盘 '+money(q.close)+' USDT':q.cooldown?'冷却中 · 最早 '+hm(remember()+7*F)+' 再触发':'多空分数未分出达标方向',q.side)
}
function openTape(){
 const e=++epoch
 clearTimeout(reconnect);clearInterval(interval);socket?.close()
 tape=new Tape();disconnected=false
 if(mode!=='full'||document.hidden)return
 let ws
 try{ws=socket=new WebSocket('wss://ws.okx.com/ws/v5/business')}
 catch{disconnected=true;reconnect=setTimeout(openTape,10000);return}
 let latest=Date.now()
 ws.onopen=()=>e===epoch&&ws.send(JSON.stringify({op:'subscribe',args:[{channel:'trades-all',instId:'BTC-USDT-SWAP'}]}))
 ws.onmessage=({data})=>{
  if(e!==epoch)return
  try{
   const item=JSON.parse(data)
   check(!item.event||item.event==='subscribe')
   if(!item.data)return
   check(item.arg.channel==='trades-all')
   for(const row of item.data){
    const gap=tape.prev&&tape.prev+1!==Number(row.tradeId)
    tape.ingest(row)
    if(gap&&snap){clearScore();out('等待','逐笔成交不连续，重新积累')}
   }
   latest=Date.now();disconnected=false
  }catch{tape=new Tape();if(snap){clearScore();out('等待','逐笔数据异常，重新核验')}ws.close()}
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
 $('refresh').disabled=true
 try{
  const m=model||await load(venue+'.json')
  if(token!==seq)return
  check(m.venue===venue&&m.kind==='V18-R15','模型与市场不匹配')
  model=m
  const data=await snapshot(m)
  if(token!==seq)return
  snap=data;display();due=Date.now()+6500
 }catch(err){
  if(token!==seq)return
  reset((err.name==='TypeError'?'无法连接交易所，可手动切换市场':err.name==='TimeoutError'?'连接超时':err.message)+' · 稍后重试')
  due=Date.now()+18000
 }finally{if(token===seq){loading=false;$('refresh').disabled=false}}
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
  check(Date.now()+snap.delta>=snap.end&&Date.now()+snap.delta<snap.end+F,'等待下一根收盘')
  snap.trade=q;show('quote',money(q.price));show('time',time(q.t)+' · 北京时间');due=Date.now()+6500
 }catch(e){if(token===seq){reset('最新报价待重新核验');due=Date.now()+3000}}
 finally{if(token===seq)loading=false}
}
setInterval(()=>{
 if(document.hidden)return
 if(snap){
  const t=Date.now()+snap.delta
  if(t<snap.end||t>=snap.end+F||snap.trade.t>t+1600||t-snap.trade.t>=12000){seq++;loading=false;reset('正在重新核验');due=Date.now()+1300}
 }
 if(Date.now()>=due&&!loading)(snap?quote:sync)()
},1000)
function activate(){
 seq++;model=null;loading=false;reset()
 for(const id of ['bn','okx','price','full']){$(id).classList.toggle('on',id===venue||id===mode);$(id).setAttribute('aria-pressed',String(id===venue||id===mode))}
 show('pair',(venue==='bn'?'币安 BTCUSDT':'OKX BTC-USDT-SWAP')+' · 最新价')
 show('modeText',mode==='full'?'逐笔成交核验 · 请保持页面在前台':venue==='bn'?'币安实时仅量价版 · 完整版可查历史':'量价、指数与标记价格 · 不含逐笔成交')
 $('full').disabled=venue==='bn'
 history.switchVenue(venue);openTape();sync()
}
$('bn').onclick=()=>{if(venue!=='bn'){venue='bn';mode='price';activate()}}
$('okx').onclick=()=>{if(venue!=='okx'){venue='okx';mode='price';activate()}}
for(const id of ['price','full'])$(id).onclick=()=>{if(id!==mode){mode=id;activate()}}
$('refresh').onclick=()=>{history.retry();if(!loading)sync()}
for(const el of document.querySelectorAll('[data-n]'))el.onclick=()=>{
 period=+el.dataset.n
 for(const b of document.querySelectorAll('[data-n]')){
  b.classList.toggle('on',b===el)
  b.setAttribute('aria-pressed',String(b===el))
 }
 draw()
}
document.addEventListener('visibilitychange',()=>{
 seq++;loading=false;reset();openTape();if(!document.hidden)sync()
})
activate()
