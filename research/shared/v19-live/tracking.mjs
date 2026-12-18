import {F} from './v18/engine.mjs'
import {Journal,stats,judgement,csv,exchangeNow,candles,markets,HORIZON,prefix} from './journal.mjs'

const $=id=>document.getElementById(id)
const names={bn:'币安',okx:'OKX'}
const date=t=>new Date(t+28800000).toISOString().slice(5,16).replace('T',' ')
const money=x=>x.toLocaleString('en-US',{maximumFractionDigits:2})
const signed=x=>(x>0?'+':'')+x.toFixed(2)+' bp'
const accuracy=(x,n)=>n?(100*x/n).toFixed(1)+'%':'—'

function summary(k,rows){
 const {n,right,delayed,pending,mean}=stats(rows)
 const bySide=s=>{
  const v=stats(rows.filter(r=>r.side===s))
  return (s===1?'多':'空')+' '+(v.n?v.right+'/'+v.n+' · '+accuracy(v.right,v.n):'—')
 }
 return '<article><div class="row"><b>'+names[k]+'</b><span class="note">已核对 '+n+'　待核对 '+pending+'</span></div>'+
  '<div class="live-rate"><strong>'+accuracy(right,n)+'</strong><span>发信方向正确率'+(n?' · '+right+'/'+n:'')+'</span></div>'+
  '<div class="row live-split"><span>'+bySide(1)+'</span><span>'+bySide(-1)+'</span></div>'+
  '<div class="row note"><span>延迟后正确率 '+accuracy(delayed,n)+'</span><span>净均值 '+(n?signed(mean):'—')+'</span></div></article>'
}

function detail(r,now){
 const v=judgement(r),due=r.end+HORIZON
 const tag=v?(v.right?'正确':'错误'):(now>=due?'待补查':'待到期')
 return '<details><summary><span>'+names[r.venue]+'</span><b class="badge '+(r.side>0?'up':'dn')+'">'+
  (r.side>0?'多':'空')+'</b><span>'+date(r.end)+'</span><span>'+tag+'</span><strong class="'+
  (!v?'':v.net>0?'up':'dn')+'">'+(v?signed(v.net):date(due).slice(6)+' 到期')+'</strong></summary>'+
  '<div class="expanded"><div>'+r.kind+'　收盘后 '+((r.recorded-r.end)/1000).toFixed(1)+' 秒记录<br>'+
  '多分 '+r.long.toFixed(5)+'　空分 '+r.short.toFixed(5)+'　门槛 '+r.cut.toFixed(5)+'<br>'+
  '发信 '+date(r.end)+'　'+money(r.close)+' USDT</div><div>模拟入场 '+date(r.end+F)+
  (v?'　'+money(r.result.entry)+' USDT':'')+'<br>到期 '+date(due)+(v?'　'+money(r.result.finish)+' USDT':'')+
  '<br>'+(v?'延迟后方向'+(v.delayed?'正确':'错误')+'　核对于 '+date(r.result.checked):'暂不计入正确率和收益')+'</div></div></details>'
}

export function tracking(){
 let storage
 try{
  storage=globalThis.localStorage
  storage?.setItem(prefix+'probe','1')
  storage?.removeItem(prefix+'probe')
 }catch{storage=undefined}
 const book=new Journal(storage)
 const feeds={bn:'校验中',okx:'校验中'}
 const busy=new Set(),failed=new Map()
 let page=8,nextCheck=0
 function render(){
  const rows=book.list()
  const open=new Set(Array.from($('liveRows').querySelectorAll?.('details[open]')||[],d=>d.dataset.key))
  $('liveSummary').innerHTML=markets.map(k=>summary(k,book.list(k))).join('')
  $('liveStorage').textContent=(book.volatile?'存储不可用或已满，新记录可能只保留到关页。':'仅存本浏览器，清理站点数据会丢失记录。')+
   (book.invalid?' 部分记录未通过校验，已排除。':'')
  $('liveStorage').className=book.volatile||book.invalid?'note gold':'note'
  $('liveDownload').disabled=!rows.length
  $('liveRows').innerHTML=rows.slice(0,page).map(r=>{
   const key=r.venue+'-'+r.end
   return detail(r,Date.now()).replace('<details>','<details data-key="'+key+'"'+(open.has(key)?' open':'')+'>')
  }).join('')||'<p class="note">等待首条已确认的多空信号。观望和超时信号不计入。</p>'
  $('liveMore').hidden=rows.length<=page
  $('liveCount').textContent='实测记录 '+rows.length+' 条 · 北京时间'
  $('liveRetry').hidden=!rows.some(r=>!r.result&&Date.now()>=r.end+HORIZON)
 }
 function status(k,msg){
  feeds[k]=msg
  $('liveFeed').textContent=markets.map(m=>names[m]+' '+feeds[m]).join('　·　')
 }
 function capture(settings,data,q,observed){
  const k=settings.venue
  const r=book.observe(settings,q,observed)
  let changed=!!r
  for(const row of book.list(k)){
   if(row.result||row.end<data.bars[0][0]||row.end+HORIZON>data.end)continue
   try{changed=book.settle(row,data.bars,observed)||changed}catch{ /* Independent retry below. */ }
  }
  status(k,date(data.end).slice(6)+' 已核验')
  if(changed)render()
  return r
 }
 async function settle(k){
  if(busy.has(k))return
  const pending=book.list(k).filter(r=>!r.result&&Date.now()+60000>=r.end+HORIZON)
  if(!pending.length)return
  busy.add(k)
  try{
   const now=await exchangeNow(k)
   const ready=pending.filter(r=>now>=r.end+HORIZON)
    .sort((a,b)=>(failed.get(a)||0)-(failed.get(b)||0)||a.end-b.end)
   for(const row of ready.slice(0,4)){
    if(document.hidden)break
    try{
     const bars=await candles(row,now)
     book.settle(row,bars,now)
     failed.delete(row)
    }catch{failed.set(row,Date.now())}
   }
  }catch{ /* A failed clock check must leave all results pending. */ }
  finally{busy.delete(k);render()}
 }
 function retry(force=false){
  if(document.hidden||(!force&&Date.now()<nextCheck))return
  nextCheck=Date.now()+30000
  for(const k of markets)void settle(k)
 }
 $('liveMore').onclick=()=>{page+=20;render()}
 $('liveRetry').onclick=()=>retry(true)
 $('liveDownload').onclick=()=>{
  const a=document.createElement('a')
  const url=URL.createObjectURL(new Blob([csv(book.list())],{type:'text/csv;charset=utf-8'}))
  a.href=url;a.download='BTC-V19-'+new Date().toISOString().slice(0,10)+'.csv'
  a.click()
  setTimeout(()=>URL.revokeObjectURL(url),30000)
 }
 globalThis.addEventListener?.('storage',e=>{
  if(e.key?.startsWith(prefix)&&e.newValue&&e.key!==prefix+'probe'){book.read(e.key);render()}
 })
 render()
 return {book,status,capture,retry}
}
