import {F} from './v18/engine.mjs'
import {H,result,summarize} from './direction.mjs'
import {sheet} from './paper.mjs'
const label=n=>n>0?'偏涨':n<0?'偏跌':'持平'
const price=v=>v.toFixed(1)
const pct=(a,b)=>b?(100*a/b).toFixed(1)+'%':'—'
const time=t=>new Date(t+8*H).toISOString().slice(5,16).replace('T',' ')
const hm=t=>time(t).slice(6)
const money=n=>(n>0?'+':'')+n.toFixed(2)
const names={bn:'币安',okx:'OKX'}
export function answers(doc,win,book){
  const el=id=>doc.getElementById(id)
  const put=(id,value)=>{el(id).textContent=value}
  const pressed=(id,on)=>el(id).setAttribute('aria-pressed',String(on))
  let k='okx',local=false,hourly=false,index=0,rows=[],lastKey=''
  const cap=10
  function table(){
    const total=Math.ceil(rows.length/cap)
    index=Math.min(index,Math.max(0,total-1))
    const cells=rows.slice(index*cap,(index+1)*cap).map(r=>{
      const v=result(r)
      const change=v?(v.correct?'对':'错'):r.side?'待核':'—'
      const prices=r.finish?price(r.entry)+'<small>'+price(r.finish)+'</small>':hm(r.end+H)+'<small>到期</small>'
      return '<tr><td>'+hm(r.end)+'<small>'+time(r.end).slice(0,5)+'</small></td><td>'+label(r.side)+
        '</td><td>'+prices+'</td><td>'+change+'</td><td>'+(v?money(v.net):'—')+'</td></tr>'
    })
    el('testRows').innerHTML=cells.join('')
    el('prevTests').disabled=index===0
    el('nextTests').disabled=index+1>=total
    put('testPage',total?(index+1)+' / '+total:'暂无数据')
  }
  function details(){
    const past=book.past(k),front=book.list(k)
    const choices=local?front:past.rows
    rows=hourly?choices.filter(r=>r.end%H===0):choices
    const summary=summarize(rows),n=summary.n
    pressed('recentTab',!local);pressed('localTab',local);pressed('hoursOnly',hourly)
    put('hoursOnly',hourly?'看全部时点':'只看整点')
    put('localTab','本机实测 · '+front.length)
    el('answersList').hidden=!rows.length
    el('testStats').hidden=!n
    el('saveTests').disabled=!rows.length
    el('paperAgain').hidden=local?!summary.pending:!past.error
    el('paperAgain').disabled=local?book.busy(k):past.loading
    put('paperAgain',local?'补查到期行情':'重试回放')
    const interval=hourly?'整点':'每 5 分钟'
    let msg=names[k]+' · '+interval+' · '
    if(local)msg+=rows.length?n+' 次已核对，'+summary.pending+' 次待核对'+(summary.ties?'，'+summary.ties+' 次持平':''):
      hourly?'尚未记录整点测验':'保持前台，等待已核验的行情。'
    else if(!past.rows.length)msg+=past.error?'历史数据未核验，稍后重试。':past.loading?'正在复算已到期的测验…':'等待行情核验'
    else msg+='截至 '+time(past.end)+' 已到期 · '+n+' 次'
    put('testSource',msg)
    put('paperWarning',local&&book.problem(k)?'本机存储受限或记录异常，请及时导出。':
      !local&&past.rows.length&&past.error?'新回放暂不可用，以上为上次核验的时段。':'')
    put('testRate',pct(summary.correct,n));put('testRight',summary.correct+' / '+n+' 次')
    put('testGain',pct(summary.wins,n));put('testNet',summary.wins+' / '+n+' 次')
    put('paperMean',n?'每笔模拟 1 万 USDT，扣费后平均 '+money(summary.net)+' USDT。':'')
    const low=summarize(rows.filter(r=>r.rule==='below'))
    put('avoid',low.n?'未过预警门槛的 '+low.n+' 次里，跟随预测模拟，扣费后 '+low.wins+' 次赚钱，'+
      (low.n-low.wins)+' 次没赚。':'这个时段没有未过线且已核对的测验。')
    const r=rows.find(r=>r.side&&r.finish)
    if(r){
      const v=result(r)
      put('lastDone','最近一次 · '+time(r.end)+' '+label(r.side)+'，'+price(r.entry)+
        (r.entry===r.finish?' 持平于 ':r.entry<r.finish?' 涨到 ':' 跌到 ')+price(r.finish)+'，'+(v.correct?'猜对了。':'猜错了。'))
    }else put('lastDone',summary.pending?'最早待核对的测验在 '+time(rows.filter(r=>r.side&&!r.finish).at(-1).end+H)+' 到期。':'')
    table()
  }
  function redraw(){index=0;details()}
  el('localTab').onclick=()=>{local=true;redraw()}
  el('recentTab').onclick=()=>{local=false;redraw()}
  el('hoursOnly').onclick=()=>{hourly=!hourly;redraw()}
  el('paperAgain').onclick=async()=>{await (local?book.retry(k,true):book.history(k,true));details()}
  el('saveTests').onclick=()=>{
    if(!rows.length)return
    const kind=local?'observed':'replay'
    const url=URL.createObjectURL(new Blob([sheet(k,rows,kind)],{type:'text/csv;charset=utf-8'}))
    const a=doc.createElement('a')
    a.href=url;a.download='BTC-D1-'+k+'-'+kind+(hourly?'-hour':'')+'.csv'
    a.click();win.setTimeout(()=>URL.revokeObjectURL(url),30000)
  }
  el('prevTests').onclick=()=>{if(index>0){index--;table()}}
  el('nextTests').onclick=()=>{if((index+1)*cap<rows.length){index++;table()}}
  function paint(venue,x){
    if(k!==venue){k=venue;index=0}
    const key=[k,x.mode,x.end,book.rev].join(':')
    if(key===lastKey)return
    lastKey=key
    const r=x.mode==='ready'?book.get(k,x.end):null
    el('lean').dataset.side=String(r?.side||0)
    put('lean',r?label(r.side):x.mode==='pending'?'核验中':'暂停')
    put('testTime',r?hm(r.end+F)+' 起算 · '+hm(r.end+H)+' 判定':'')
    put('judgedAt',r?hm(r.end)+' 预测 · 已锁定':'等待有效报价')
    put('gateNote',r?(r.rule==='below'?'预警分达到门槛的 '+Math.floor(100*r.ratio)+'%，只记录方向测验。':r.rule==='expired'?'首次核验时已经错过预警窗口。':
      r.rule==='cooldown'?'预警处于冷却期，测验继续。':'方向测验与预警分开核对。'):'')
    details()
  }
  return {paint}
}
