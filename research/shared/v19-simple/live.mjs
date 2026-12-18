// Only the original V19 model decides a direction. Quotes can invalidate, never create, a call.
import {F,check} from './v18/engine.mjs'
import {snapshot,tick,request} from './v18/market.mjs'
import {validate,decide} from './onset.mjs'

export const WINDOW=90_000
const venues=['okx','bn']
const name={okx:'OKX',bn:'币安'}
const hm=ms=>new Date(ms+28800000).toISOString().slice(11,16)
const labels={'1':'看多','-1':'看空','0':'观望'}

export async function loadBank(k,expected){
  check(venues.includes(k),'市场不符')
  async function get(path){
    const res=await fetch(path,{cache:'no-store',signal:AbortSignal.timeout(15000)})
    check(res.ok,'模型文件未加载')
    return res.arrayBuffer()
  }
  const [params,bytes]=await Promise.all([get('models.json'),get('v18/'+k+'.json')])
  const hash=await crypto.subtle.digest('SHA-256',params)
  check([...new Uint8Array(hash)].map(b=>b.toString(16).padStart(2,'0')).join('')===expected,
    '模型参数校验失败')
  const decode=buf=>JSON.parse(new TextDecoder().decode(buf))
  const bank=decode(bytes),settings=decode(params)[k]
  await validate(bank,settings,k,bytes)
  return {settings,bank}
}

export function fresh(d,now){
  return now>=d.end && now<d.end+F && now-d.trade.t<12000 && d.trade.t<=now+1600
}
export function explain(q,last,now){
  const onlyWait=why=>({side:0,label:labels[0],why})
  if(q.cooldown) return onlyWait('上一条提醒还在冷却，最早 '+hm(last+7*F)+' 再判断方向。')
  if(q.side && now>=q.end+WINDOW) return onlyWait('收盘后 90 秒的提醒时间已过，等待下一次收盘。')
  if(q.long===q.short) return onlyWait('看涨和看跌的信号一样强，暂时没有明确方向。')
  if(!q.side) return onlyWait('看涨和看跌的信号都没达到提醒门槛，等下一个 5 分钟收盘再判断。')
  const up=q.side>0
  return {side:q.side,label:labels[q.side],why:(up?'看涨信号达到门槛，强于看跌信号。':'看跌信号达到门槛，强于看涨信号。')+
    '这次判断只使用已收盘的行情。'}
}
function failure(e,k){
  if(e?.name==='TimeoutError'||e?.name==='AbortError')return '连接超时，正在等待重新核验。'
  const s=String(e?.message||'')
  if(/HTTP 451|HTTP 403/.test(s))return name[k]+' 行情在当前网络不可用，可切换交易所。'
  if(/HTTP 429/.test(s))return name[k]+' 暂时限制了查询频率，稍后自动重试。'
  if(/有效期|校准/.test(s))return '模型有效期已结束，需要重新训练。'
  if(/模型|参数|版本/.test(s))return '模型文件未通过核验，暂时无法判断。'
  if(/冷却/.test(s))return '本机上次提醒的时间异常，无法确认冷却期。'
  if(/时钟|校时/.test(s))return '交易所时间核对失败，请检查设备时间。'
  if(/报价/.test(s))return '最新价格过期或异常，等待新报价。'
  if(/收盘|缺口|不连续|量价|异常|时间未对齐/.test(s))return '交易所行情尚未核对完整，暂不显示方向。'
  return '暂时无法核验'+name[k]+' 的行情或模型。可重试或切换交易所。'
}

// Persist just the last confirmed close, isolated from the full dashboard and any CSV import.
export function cooldown(storage){
  const memory=new Map()
  let temporary=!storage
  return {
    get temporary(){return temporary},
    read(key){
      let v=0
      try{ v=Number(storage?.getItem(key)??0) }catch{temporary=true}
      check(Number.isSafeInteger(v)&&v>=0&&v%F===0,'冷却记录异常')
      return Math.max(v,memory.get(key)||0)
    },
    save(key,t){
      memory.set(key,t)
      try{storage?.setItem(key,String(t))}catch{temporary=true}
    }
  }
}

export function feed({load,read=request,scan=snapshot,judge=decide,book,inspect=()=>{},now=Date.now,lock=(_,fn)=>fn()}){
  const cache=new Map()
  const states=new Map()
  let generation=0,active=false
  function reset(){
    generation++
    for(const k of venues) states.set(k,{data:null,due:0,error:'',busy:false})
  }
  reset()
  function resume(){active=true;reset()}
  function pause(){active=false;reset()}
  function valid(g,s,k){return active&&generation===g&&states.get(k)===s}
  function state(k){
    const s=states.get(k),time=now(),d=s.data
    if(!active)return {mode:'off',why:'返回前台后会重新核验行情。'}
    if(d && fresh(d,time+d.delta)){
      const at=time+d.delta
      const signal=explain(d.q,d.last,at)
      return {mode:'ready',...signal,trade:d.trade,bars:d.bars,end:d.end,
        left:Math.ceil((d.end+(signal.side?WINDOW:F)-at)/1000)}
    }
    if(s.error)return {mode:'error',why:s.error,retry:Math.max(0,Math.ceil((s.due-time)/1000))}
    return {mode:'pending',why:'正在核对交易所时间、已收盘行情和最新价格。'}
  }
  function invalidate(k){states.set(k,{data:null,due:0,error:'',busy:false})}
  async function refresh(k,selected=true){
    const s=states.get(k),g=generation
    if(!active||!s||s.busy||now()<s.due)return
    s.busy=true
    try{
      const old=s.data
      if(selected&&old&&fresh(old,now()+old.delta)){
        const raw=await read(k,'last')
        if(!valid(g,s,k))return
        const trade=tick(k,raw,now()+old.delta)
        check(trade.t>=old.trade.t,'报价时间倒退')
        old.trade=trade
        if(!fresh(old,now()+old.delta)){s.data=null;s.due=0;return}
        s.due=now()+6000
        return
      }
      s.data=null
      if(!cache.has(k)){
        const item=await load(k)
        if(!valid(g,s,k))return
        cache.set(k,item)
      }
      const {bank,settings}=cache.get(k)
      const d=await scan(bank,read)
      if(!valid(g,s,k))return
      const key=['simple',settings.kind,k,settings.start].join('.')
      await lock(key,()=>{
        if(!valid(g,s,k))return
        const last=book.read(key)
        const q=judge(bank,settings,d,last)
        const at=now()+d.delta
        check(fresh(d,at),'报价过期')
        inspect(settings,d,q,at,last,bank)
        if(q.side&&!q.cooldown&&at<d.end+WINDOW&&last!==d.end)book.save(key,d.end)
        s.data={...d,q,last}
        s.error=''
        s.due=selected?now()+6000:d.end+F-d.delta+1800
      })
    }catch(e){
      if(!valid(g,s,k))return
      s.data=null
      s.error=failure(e,k)
      s.due=now()+(/HTTP 429|HTTP 451|HTTP 403|有效期/.test(e.message)?60000:15000)
    }finally{s.busy=false}
  }
  return {state,refresh,resume,pause,invalidate}
}
