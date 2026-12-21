// Embedded by build.py. Browser forecasts and signed research snapshots stay separate.
const key='btc.v23.d1.visible.',F=300000,hs=[30,45,60],symbols={okx:'BTC-USDT-SWAP',bn:'BTCUSDT'}
const base={okx:'https://www.okx.com/api/v5/',bn:'https://fapi.binance.com/fapi/'}
const memory=new Map(),clock={},running={},checkAt={}
const msg={okx:'核验行情中',bn:'核验行情中'}
let venue='okx',generation=0,visible=false,inflight=false,attempt=0,volatile=false
function requireOK(test,why='行情格式不符'){if(!test)throw Error(why)}
function load(id){
 let raw
 try{raw=localStorage.getItem(id)}catch{volatile=true}
 if(raw)try{
  const r=JSON.parse(raw)
  requireOK(r.version==='V23-D1'&&r.venue in symbols&&r.bar%F===0&&id===key+r.venue+'.'+r.bar&&
   Number.isSafeInteger(r.issued)&&r.issued>=r.bar&&r.issued<r.bar+90000&&Number.isFinite(r.price)&&r.price>0&&
   r.directions.length===3&&r.directions.every(x=>x===1||x===-1)&&r.results.length===3)
  for(const [i,x] of r.results.entries())if(x&&!x.missing){
   const due=r.issued+hs[i]*60000
   requireOK(x.t>=due&&x.t<=x.received&&x.received<=due+15000&&x.price>0&&Number.isFinite(x.price)&&
    x.correct===((x.price-r.price)*r.directions[i]>0))
  }
  memory.set(id,r)
 }catch{volatile=true}
 return memory.get(id)
}
function put(r){
 const id=key+r.venue+'.'+r.bar
 memory.set(id,r)
 try{localStorage.setItem(id,JSON.stringify(r))}catch{volatile=true}
}
try{
 for(let i=0;i<localStorage.length;i++){
  const id=localStorage.key(i)
  if(id?.startsWith(key))load(id)
 }
}catch{volatile=true}
function rows(k){return [...memory.values()].filter(r=>r.venue===k).sort((a,b)=>b.issued-a.issued)}
function paint(preview){
 const a=rows(venue)
 if(preview)a.unshift(preview)
 window.render({venue,rows:a,status:msg[venue],
  warning:volatile?'本机存储不可用或记录异常，请及时导出。':''})
}
async function fetchMarket(k,path){
 const res=await fetch(base[k]+path,{cache:'no-store',credentials:'omit',redirect:'error',referrerPolicy:'no-referrer',signal:AbortSignal.timeout(6200)})
 requireOK(res.ok,'交易所 HTTP '+res.status)
 const x=await res.json()
 if(k==='okx'){
  requireOK(x?.code==='0'&&x.data?.length>0,'交易所无有效行情')
  return x.data
 }
 return x
}
const exchangeNow=k=>Date.now()+(clock[k]?.offset||0)
async function syncClock(k){
 if(clock[k]&&Date.now()-clock[k].at<120000)return
 const start=Date.now(),ok=k==='okx'
 const x=await fetchMarket(k,ok?'public/time':'v1/time')
 const end=Date.now(),t=+(ok?x[0].ts:x.serverTime)
 const offset=Math.round(t-(start+end)/2)
 requireOK(end>=start&&end-start<4000&&Number.isSafeInteger(t)&&Math.abs(offset)<30000,'交易所校时失败')
 clock[k]={offset,at:end}
}
async function closed(k,bar){
 const ok=k==='okx'
 const a=await fetchMarket(k,ok?'market/candles?instId=BTC-USDT-SWAP&bar=5m&limit=300':'v1/klines?symbol=BTCUSDT&interval=5m&limit=300')
 return a.filter(x=>+x[0]<bar&&+x[0]>=bar-289*F).map(x=>{
  const t=+x[0]+F,volume=+x[ok?6:5]
  requireOK(ok?x[8]==='1':+x[6]===t-1,'等待本所确认收盘')
  const [open,high,low,close]=x.slice(1,5).map(Number)
  requireOK(+x[7]/volume>=low-.01&&+x[7]/volume<=high+.01,'量价未通过校验')
  return {t,open,high,low,close,volume}
 }).sort((a,b)=>a.t-b.t)
}
async function last(k){
 const ok=k==='okx'
 const a=await fetchMarket(k,ok?'market/trades?instId=BTC-USDT-SWAP&limit=1':'v1/trades?symbol=BTCUSDT&limit=1')
 const x=a[0],t=+(ok?x.ts:x.time),price=+(ok?x.px:x.price),at=exchangeNow(k)
 requireOK(a.length===1&&(ok?x.instId===symbols[k]:!x.symbol||x.symbol===symbols[k]),'合约不符')
 requireOK(Number.isSafeInteger(t)&&price>0&&Number.isFinite(price)&&at>=t&&at-t<=5000,'等待新成交报价')
 return {price,t}
}
const frame=()=>new Promise(resolve=>requestAnimationFrame(resolve))
const shown=(k,g)=>visible&&!document.hidden&&k===venue&&g===generation
async function issue(k,g){
 await syncClock(k)
 const at=exchangeNow(k),bar=Math.floor(at/F)*F
 const next=bar+F-clock[k].offset+2000
 const waitLabel='下次观察 '+new Date(bar+F+28800000).toISOString().slice(11,16)+' · 保持方向区可见'
 if(load(key+k+'.'+bar)||at>=bar+90000){
  msg[k]=waitLabel
  if(shown(k,g))attempt=next
  return
 }
 const bars=await closed(k,bar)
 requireOK(bars.at(-1)?.t===bar,'尚无最近一根已确认行情')
 const decision=predict(weights[k],bars)
 const quote=await last(k)
 if(!shown(k,g))return
 const record=async()=>{
  if(!shown(k,g)||load(key+k+'.'+bar))return
  const stamp=exchangeNow(k)
  requireOK(stamp<bar+90000&&quote.t>=bar&&stamp-quote.t<=5000,'已超出本根观察窗口')
  const r={version:'V23-D1',venue:k,issued:stamp,bar,price:quote.price,tradeTime:quote.t,
            results:[null,null,null],...decision}
  msg[k]='正在确认方向区可见'
  paint(r)
  await frame();await frame()
  if(!shown(k,g))return
  r.issued=exchangeNow(k)
  requireOK(r.issued>=stamp&&r.issued<bar+90000&&r.issued-quote.t<=5000,'等待下一次新鲜报价')
  put(r)
  msg[k]=waitLabel
  attempt=next
 }
 if(navigator.locks)await navigator.locks.request(key+k+'.'+bar,record)
 else await record()
}
async function settle(k){
 if(document.hidden||running[k]||Date.now()<checkAt[k])return
 const pending=rows(k).filter(r=>hs.some((h,j)=>!r.results[j]&&exchangeNow(k)>=r.issued+h*60000))
 if(!pending.length)return
 running[k]=true;checkAt[k]=Date.now()+1200
 try{
  await syncClock(k)
  let q=null
  if(pending.some(r=>hs.some((h,j)=>!r.results[j]&&Math.abs(exchangeNow(k)-r.issued-h*60000)<=15000))){
   try{q=await last(k)}catch{}
  }
  if(document.hidden)return
  const received=exchangeNow(k)
  for(const item of pending){
   const r=load(key+k+'.'+item.bar)||item
   let changed=false
   for(let j=0;j<3;j++){
    if(r.results[j])continue
    const x=result(r,j,q,received)
    if(x){r.results[j]=x;changed=true}
   }
   if(changed)put(r)
  }
  if(k===venue)paint()
 }catch{
  msg[k]='校时失败，等待复核到期行情'
  if(k===venue)paint()
 }finally{running[k]=false}
}
function update(){
 if(document.hidden)return
 for(const k of ['okx','bn'])void settle(k)
 if(!visible||inflight||Date.now()<attempt)return
 const k=venue,g=generation
 inflight=true
 attempt=Date.now()+9000
 issue(k,g).catch(e=>{
  msg[k]=e.name==='TypeError'?'连接交易所失败，等待重试':e.message
 }).finally(()=>{inflight=false;paint()})
}
window.choose=k=>{venue=k;generation++;attempt=0;paint();update()}
window.refreshForecast=()=>{attempt=0;update()}
window.exportRecords=()=>{
 const a=document.createElement('a')
 const url=URL.createObjectURL(new Blob([JSON.stringify([...memory.values()],null,2)],{type:'application/json'}))
 a.href=url;a.download='V23-D1-visible.json';a.click()
 setTimeout(()=>URL.revokeObjectURL(url),30000)
}
window.addEventListener('storage',e=>{if(e.key?.startsWith(key)&&e.newValue){load(e.key);paint()}})
document.addEventListener('visibilitychange',()=>{generation++;attempt=0;paint();update()})
new IntersectionObserver(([e])=>{
 visible=e.isIntersecting&&e.intersectionRatio>=.65
 if(!visible)generation++
 else attempt=0
 update()
},{threshold:[0,.65,1]}).observe(document.getElementById('live'))
setInterval(update,1000)
paint();update()
