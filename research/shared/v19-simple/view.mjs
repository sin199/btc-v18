import {notebook} from './paper.mjs'
import {answers} from './answers.mjs'
import {tracker,paintForward} from './forward.mjs'
import {cooldown,feed,loadBank} from './live.mjs'

const venueNames={bn:'币安',okx:'OKX'}
const choices=[['long',1],['short',-1],['wait',0]]
const stamp=(t,seconds=false)=>new Date(t+28800000).toISOString().slice(11,seconds?19:16)
const clock=n=>Math.floor(n/60)+':'+String(n%60).padStart(2,'0')
const pct=(a,b)=>(100*a/b).toFixed(1)+'%'
const cash=n=>n.toLocaleString('en-US',{minimumFractionDigits:1,maximumFractionDigits:1})

export function draw(doc,k,x,stats,temporary=false){
  const el=id=>doc.getElementById(id)
  const text=(id,s)=>{if(el(id).textContent!==s)el(id).textContent=s}
  const venue=venueNames[k],ready=x.mode==='ready',side=ready?x.side:null
  el('app').dataset.mode=x.mode
  for(const id of Object.keys(venueNames)) el(id).setAttribute('aria-pressed',String(id===k))
  for(const [id,n] of choices) el(id).classList.toggle('active',side===n)
  el('volatile').hidden=!temporary
  text('network',{ready:'行情已核验',error:'行情不可用',off:'已暂停',pending:'核验中'}[x.mode])
  text('call',ready?'大行情预警 · '+x.label:x.mode==='pending'?'正在核验':'暂停判断')
  text('timer',ready?(side?'本次还剩 ':'下次判断 ')+clock(x.left):x.retry?x.retry+' 秒后重试':'')
  text('pair',venue+' · BTC/USDT 永续')
  text('price',ready?cash(x.trade.price):'—')
  text('why',x.why)
  text('stamp',ready?stamp(x.end)+' 收盘判断 · '+stamp(x.trade.t,true)+' 报价':'')
  el('trend').hidden=!ready
  if(ready){
    const values=x.bars.slice(-13).map(r=>r[4])
    const min=Math.min(...values),max=Math.max(...values)
    const path=values.map((v,i)=>(i?'L':'M')+(2+i*196/12).toFixed(1)+' '+
      (max===min?23:42-(v-min)*38/(max-min)).toFixed(1)).join(' ')
    el('line').setAttribute('d',path)
    const change=100*(values.at(-1)/values[0]-1)
    el('trend').className='trend '+(change>0?'up':change<0?'down':'')
    text('hour','近 1 小时 '+(change>0?'+':'')+change.toFixed(2)+'%')
    const delta=values.at(-1)-values[0]
    const move=delta===0?'与一小时前持平':(delta>0?'比一小时前涨了 ':'比一小时前跌了 ')+cash(Math.abs(delta))+' USDT'
    text('context','最近收盘价 '+cash(values.at(-1))+'，'+move+'。')
  }else{
    el('line').setAttribute('d','')
    text('hour','')
    text('context',x.mode==='error'?'暂时不显示方向和价格，下面只保留历史回放。':'')
  }
  const group=stats[k][side||0]
  const label=side===1?'看多':side===-1?'看空':'全部多空'
  text('scope',venue+' · '+group.n+' 次'+label+'提醒')
  text('right',pct(group.right,group.n))
  text('correctN',group.right+' / '+group.n+' 次')
  text('profit',pct(group.wins,group.n))
  text('winsN',group.wins+' / '+group.n+' 次')
  text('notice',(side===0?'观望不计入胜率。':'')+'历史比例不能当作这次的胜率。')
}

export function attach(doc,win){
  const el=id=>doc.getElementById(id)
  const {stats,hash}=el('app').dataset
  const evidence=JSON.parse(stats)
  let storage
  try{storage=win.localStorage}catch{}
  const book=cooldown(storage)
  const locks=win.navigator?.locks
  const lock=(key,fn)=>locks?locks.request(key,fn):fn()
  let active='okx',visible=false,nextClick=0,previous=''
  const log=tracker({storage,hash,models:JSON.parse(el('app').dataset.models),lock,
    visible:()=>visible&&!doc.hidden})
  const test=notebook({hash,storage,lock,models:JSON.parse(el('app').dataset.models),
    visible:()=>visible&&!doc.hidden})
  const answer=answers(doc,win,test)
  const source=feed({load:k=>loadBank(k,hash),book,lock,inspect:(m,d,q,at,last,bank)=>{
    log.inspect(m,d,q,at,last)
    test.observe(m,d,q,at,bank)
  }})
  let painted=''
  const paint=()=>{
    const mark=active+'.'+log.rev
    if(mark!==painted){paintForward(doc,log,active);painted=mark}
    const x=source.state(active)
    if(x.mode==='off'&&win.navigator?.onLine===false) x.why='网络已断开，联网后自动重新核验。'
    answer.paint(active,x)
    const key=[active,x.mode,x.end,x.side,x.why,x.left,x.retry,x.trade?.t,x.trade?.price,book.temporary].join('|')
    if(key!==previous){
      draw(doc,active,x,evidence,book.temporary)
      previous=key
    }
    el('refresh').disabled=!visible||Date.now()<nextClick||x.mode==='pending'
  }
  function pump(){
    if(!visible||doc.hidden)return
    paint()
    source.refresh(active).then(paint)
    source.refresh(active==='bn'?'okx':'bn',false)
    for(const k of Object.keys(venueNames)){log.retry(k);test.retry(k)}
    if(source.state(active).mode==='ready')test.history(active)
  }
  function show(){
    visible=!doc.hidden&&win.navigator?.onLine!==false
    if(visible){source.resume();pump()}
    else hide()
  }
  function hide(){
    visible=false
    source.pause()
    paint()
  }
  for(const k of Object.keys(venueNames))el(k).onclick=()=>{
    if(k===active||!visible||doc.hidden)return
    active=k
    source.invalidate(k)
    pump()
  }
  el('refresh').onclick=()=>{
    if(!visible||doc.hidden||el('refresh').disabled)return
    nextClick=Date.now()+4000
    source.invalidate(active)
    pump()
  }
  el('checkLive').onclick=async()=>{const job=log.retry(active,true);paint();await job;paint()}
  el('exportLive').onclick=()=>{
    const link=doc.createElement('a')
    const url=URL.createObjectURL(new Blob([log.exportCSV(active)],{type:'text/csv;charset=utf-8'}))
    link.href=url
    link.download='V19-forward-'+active+'-'+new Date().toISOString().slice(0,10)+'.csv'
    link.click()
    win.setTimeout(()=>URL.revokeObjectURL(url),30000)
  }
  win.addEventListener('storage',e=>{log.changed(e);test.changed(e);paint()})
  doc.addEventListener('visibilitychange',show)
  win.addEventListener('pagehide',hide)
  win.addEventListener('pageshow',()=>{if(!visible)show()})
  win.addEventListener('offline',hide)
  win.addEventListener('online',show)
  win.setInterval(pump,500)
  show()
}
if(typeof window!=='undefined') attach(document,window)
