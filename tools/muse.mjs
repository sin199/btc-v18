// Read-only market client. No notification transport or scheduler is included.
import fs from 'node:fs'
import path from 'node:path'
import crypto from 'node:crypto'
import {execFile} from 'node:child_process'
import {promisify} from 'node:util'
import {fileURLToPath} from 'node:url'
import {F,check,classify} from '../web/engine.mjs'
import {snapshot} from '../web/market.mjs'
const here=path.dirname(fileURLToPath(import.meta.url))
const config=JSON.parse(fs.readFileSync(path.join(here,'../web/okx.json')))
const venue='okx',ttl=90000
const digest=data=>crypto.createHash('sha256').update(JSON.stringify(data)).digest('hex')
const root=path.join(here,'.btc-v18'),record=path.join(root,'paper.json')
const release=digest(config),bj=t=>new Date(t+28800000).toISOString().slice(0,19).replace('T',' ')
function inspectRecord(r){
 check(r&&r.version===release&&Array.isArray(r.calls)&&r.sha===digest([r.last,r.calls]),'记录校验失败')
 check(Number.isSafeInteger(r.last)&&r.last%F===0,'记录时间不符')
 let prev=0
 for(const a of r.calls){
  check(a.end<=r.last&&a.end>prev+6*F&&a.end%F===0&&a.close>0&&[1,-1].includes(a.side),'记录内容异常')
  prev=a.end
 }
 return r
}
function state(){
 if(!fs.existsSync(record))return {last:0,calls:[]}
 return inspectRecord(JSON.parse(fs.readFileSync(record)))
}
function writeRecord(x){
 const tmp=record+'.'+crypto.randomUUID()
 fs.writeFileSync(tmp,JSON.stringify({...x,version:release,sha:digest([x.last,x.calls])}),{mode:0o600,flag:'wx'})
 fs.renameSync(tmp,record)
}
function stats(calls){
 const due=calls.filter(r=>r.result!=null)
 return {count:calls.length,correct:due.filter(a=>(a.result-a.close)*a.side>0).length,evaluated:due.length,unverified:calls.filter(r=>r.result==null&&r.end+12*F<Date.now()).length}
}
function processBar(old,s,q,now){
 check(s.end>=old.last,'收盘时间倒退')
 const calls=old.calls.map(a=>{
  if(a.result!=null||s.end<a.end+12*F)return a
  const bar=s.bars.find(r=>r[0]+F===a.end+12*F)
  return bar?{...a,result:bar[4]}:a
 })
 const deadline=s.end+ttl,duplicate=s.end===old.last
 const notify=!!q.side&&!duplicate&&now>=s.end&&now<deadline
 if(notify)calls.push({end:s.end,side:q.side,close:q.close})
 const state={last:s.end,calls}
 const text=notify?'BTC V18 量价版 · 模拟 '+(q.side>0?'多':'空')+' · 已确认\nOKX BTC-USDT-SWAP\n最新成交 '+s.trade.price+' USDT · '+bj(s.trade.t)+'\n5 分钟收盘 '+q.close+' · '+bj(s.end)+'\n方向复核 '+bj(s.end+12*F)+' 北京时间\n仅作研究，未通过成本检验。':''
 return {state,payload:{ok:true,venue:'OKX BTC-USDT-SWAP',variant:'V18 Price',notify,deliverBeforeMs:deadline,message:text,status:duplicate?'重复':now>=deadline?'已过发送时间':notify?'已确认':'观望',stats:stats(calls)}}
}
async function main(){
 const arg=process.argv[2]
 if(arg==='--test'){
  const t=config.start+10*F,s={end:t,bars:[],trade:{price:10,t}},q={side:1,close:10},a={last:0,calls:[]}
  const x=processBar(a,s,q,t+15000)
  check(config.venue==='okx'&&config.kind==='V18-R15'&&config.price.w.length===37&&config.bank.length===1024)
  check(x.payload.notify&&!processBar(x.state,s,q,t+16000).payload.notify&&!processBar(a,s,q,t+ttl).payload.notify)
  check(!processBar(a,s,{...q,side:0},t+1000).payload.notify)
  check(processBar(x.state,{...s,end:t+12*F,bars:[[t+11*F,9,11,9,11]]},{side:0},t+12*F+10000).payload.stats.correct===1)
  return {ok:true,release,notify:false,test:'模型结构、重复、过期、观望及一小时复核通过'}
 }
 if(arg==='--status')return {ok:true,notify:false,...stats(state().calls)}
 check(arg==='--check'||arg==='--run','参数应为 --test / --check / --run / --status')
 globalThis.fetch=async url=>{
  check(url.startsWith('https://www.okx.com/api/v5/'),'来源错误')
  const r=await promisify(execFile)('curl',['-q','-fsS','--max-time','9',url],{maxBuffer:3000000})
  return {ok:true,json:async()=>JSON.parse(r.stdout)}
 }
 const s=await snapshot(config)
 const calc=r=>classify(config,venue,s.bars,s.end,s.htf,null,r.calls.at(-1)?.end||0)
 if(arg==='--check'){calc(state());return {ok:true,release,notify:false,venue:'OKX BTC-USDT-SWAP',variant:'V18 Price',closed:bj(s.end),expires:bj(config.expires)}}
 fs.mkdirSync(root,{recursive:true,mode:0o700})
 const lock=path.join(root,'lock');fs.mkdirSync(lock)
 try{
  const old=state(),now=Date.now()+s.delta
  check(now-s.trade.t<12000&&now>=s.end&&now<s.end+F,'行情过期')
  const r=processBar(old,s,calc(old),now)
  writeRecord(r.state)
  return r.payload
 }finally{fs.rmdirSync(lock)}
}
main().then(x=>console.log(JSON.stringify(x))).catch(e=>{
 console.log(JSON.stringify({ok:false,notify:false,status:'暂停',reason:e.message.slice(0,150)}))
 process.exitCode=1
})
