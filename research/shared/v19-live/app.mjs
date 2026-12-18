import {F,check} from './v18/engine.mjs'
import {plot} from './v18/chart.mjs'
import {snapshot,tick,request} from './v18/market.mjs'
import {validate,decide} from './onset.mjs'
import {setup} from './review.mjs'
import {tracking} from './tracking.mjs'
import {WINDOW} from './journal.mjs'

const $=id=>document.getElementById(id),show=(id,v)=>$(id).textContent=v
const money=n=>n.toLocaleString('en-US',{minimumFractionDigits:1,maximumFractionDigits:1})
const time=t=>new Date(t+28800000).toISOString().slice(5,19).replace('T',' ')
const hm=t=>time(t).slice(6,11),pct=v=>(100*v).toFixed(2)+'%'
async function read(path){
 const res=await fetch(path,{cache:'no-store',signal:AbortSignal.timeout(15000)})
 check(res.ok,'模型或复盘未加载')
 return res
}
const history=setup(async()=> (await read('history.json')).json())
const cache=new Map(),seen=new Map(),live=tracking()
const scans=new Map(),nextScan={bn:0,okx:0}
let venue='okx',period=48,seq=0,snap=null,due=0,loading=false
async function model(k){
 if(cache.has(k))return cache.get(k)
 const [param,source]=await Promise.all([read('models.json'),read('v18/'+k+'.json')])
 const bytes=await source.arrayBuffer(),bank=JSON.parse(new TextDecoder().decode(bytes))
 const settings=(await param.json())[k]
 await validate(bank,settings,k,bytes)
 cache.set(k,{bank,settings})
 return cache.get(k)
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
function reset(reason){
 snap=null
 draw()
 show('quote','—')
 show('time',reason?'实时行情暂停':'等待交易所时间')
 show('state',reason?'已暂停':'校验中')
 show('empty',reason?'等待行情重新核验':'等待已收盘行情')
 $('state').className='gold'
 show('close','收盘 —');show('next','复核 —')
 for(const id of ['long','short'])show(id,'—')
 $('lm').value=$('sm').value=0
 show('cut','触发门槛 —')
 out(reason?'暂停':'校验中',reason||'正在连接交易所')
}
function clock(){
 const now=Date.now()+snap.delta
 const {q,end}=snap
 if(now<end||now>=end+F||now-snap.trade.t>=12000||snap.trade.t>now+1600){
  seq++;loading=false;reset('正在重新核验');due=Date.now()+1300
  return
 }
 const left=Math.ceil((end+F-now)/1000)
 show('next','下次复核 '+Math.floor(left/60)+'分'+String(left%60).padStart(2,'0')+'秒')
 if(q.side&&now>=end+WINDOW)out('观望','本根确认窗口已过，不补发')
}
function display(){
 const {end,trade,q,last}=snap
 show('quote',money(trade.price));show('time',time(trade.t)+' · 北京时间')
 show('state','报价已核验');$('state').className='up'
 show('close',hm(end)+' 收盘')
 draw()
 const scale=Math.max(q.cut,q.long,q.short)
 for(const [n,id] of [['long','lm'],['short','sm']]){
  show(n,q[n].toFixed(5));$(id).max=scale*1.1;$(id).value=q[n]
 }
 show('cut','触发门槛 '+q.cut.toFixed(5))
 out(q.side>0?'多':q.side<0?'空':'观望',q.side?'模拟确认 · 收盘 '+money(q.close)+' USDT':
  q.cooldown?'冷却中 · 最早 '+hm(last+7*F)+' 复核方向':
  q.long===q.short?'多空同分，等待下一根':'两侧都未达到门槛',q.side)
 clock()
}
// Shared capture for the visible chart and the other venue. Quote refresh never creates a signal.
async function scan(k){
 if(scans.has(k))return scans.get(k)
 const token=seq
 const current=async()=>{
  const {bank,settings}=await model(k)
  if(token!==seq||document.hidden)return
  const data=await snapshot(bank)
  function commit(){
   if(token!==seq||document.hidden)return
   const key=[settings.kind,k,settings.start].join('.')
   let last=Math.max(seen.get(key)||0,live.book.last(settings))
   try{last=Math.max(last,Number(localStorage.getItem(key)))}catch{}
   let q=decide(bank,settings,data,last)
   const now=Math.floor(Date.now()+data.delta)
   check(now>=data.end&&now<data.end+F&&now-data.trade.t<12000&&data.trade.t<=now+1600,'报价待重新核验')
   const saved=live.capture(settings,data,q,now)
   if(saved){
    seen.set(key,data.end)
    try{localStorage.setItem(key,String(data.end))}catch{}
    q={...q,close:saved.close,long:saved.long,short:saved.short,side:saved.side,cut:saved.cut}
   }
   nextScan[k]=data.end+F-data.delta+3000
   return {...data,q,last}
  }
  if(token!==seq||document.hidden)return
  const locks=globalThis.navigator?.locks
  return locks?locks.request('v19-observe-'+k,commit):commit()
 }
 const promise=current().catch(err=>{
  if(token===seq){
   nextScan[k]=Date.now()+15000
   live.status(k,'待重试')
  }
  throw err
 }).finally(()=>{if(scans.get(k)===promise)scans.delete(k)})
 scans.set(k,promise)
 return promise
}
function watch(){
 if(document.hidden)return
 const other=venue==='bn'?'okx':'bn'
 if(Date.now()>=nextScan[other]&&!scans.has(other))scan(other).catch(()=>{})
 live.retry()
}
async function sync(){
 if(loading||document.hidden)return
 loading=true
 const token=seq
 $('refresh').disabled=true
 try{
  const data=await scan(venue)
  if(token!==seq||!data)return
  snap=data
  due=Date.now()+6000
  display()
 }catch(err){
  if(token!==seq)return
  reset((err.name==='TypeError'?'无法连接行情或模型，可切换市场':err.name==='TimeoutError'?'连接超时':err.message)+' · 稍后重试')
  due=Date.now()+15000
 }finally{if(token===seq){loading=false;$('refresh').disabled=false}}
}
async function quote(){
 const token=seq
 loading=true
 try{
  const data=await request(venue,'last')
  if(token!==seq||!snap)return
  const q=tick(venue,data,Date.now()+snap.delta)
  check(q.t>=snap.trade.t)
  snap.trade=q;show('quote',money(q.price));show('time',time(q.t)+' · 北京时间')
  due=Date.now()+6000
  clock()
 }catch{
  if(token===seq){reset('最新报价待重新核验');due=Date.now()+3000}
 }finally{if(token===seq)loading=false}
}
setInterval(()=>{
 if(document.hidden)return
 watch()
 if(snap)clock()
 if(Date.now()>=due&&!loading)(snap?quote:sync)()
},1000)
function activate(){
 seq++;scans.clear();loading=false;due=0;reset()
 for(const id of ['bn','okx']){
  $(id).classList.toggle('on',id===venue)
  $(id).setAttribute('aria-pressed',String(id===venue))
 }
 show('pair',(venue==='bn'?'币安 BTCUSDT':'OKX BTC-USDT-SWAP')+' · 最新价')
 history.switchVenue(venue)
 sync()
 watch()
}
for(const id of ['bn','okx'])$(id).onclick=()=>{if(venue!==id){venue=id;activate()}}
$('refresh').onclick=()=>{history.retry();live.retry(true);if(!loading)sync()}
for(const el of document.querySelectorAll('[data-n]'))el.onclick=()=>{
 period=+el.dataset.n
 for(const b of document.querySelectorAll('[data-n]')){
  b.classList.toggle('on',b===el)
  b.setAttribute('aria-pressed',String(b===el))
 }
 draw()
}
document.addEventListener('visibilitychange',()=>{
 if(!document.hidden){nextScan.bn=nextScan.okx=0;activate();live.retry(true)}
 else{seq++;loading=false;reset()}
})
activate()
