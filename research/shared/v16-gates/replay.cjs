// V16 as archived. Variants only change the entry test and its sign on the opening bar.
const fs=require('node:fs'),assert=require('node:assert/strict'),z=require('node:zlib')
const {execFileSync}=require('node:child_process')
const {createHash}=require('node:crypto')
const commit='24c949d38e00ae6fd6a97fd3a777c15f384f30eb'
const src=(file,version='v16')=>execFileSync('git',['show',commit+':versions/'+version+'/src/'+file],{cwd:__dirname,encoding:'utf8'})
const source=src('trend.js')
assert.equal(source,src('trend.js','v17'))
assert.equal(createHash('sha1').update('blob '+Buffer.byteLength(source)+'\0').update(source).digest('hex'),'d83d53d0fe754fa51950882390a7268fc0fcf15b')
const F=300000,H=12*F,Q=3*F,D=24*H,B=4*H
const [label,zero,first,n]=process.argv.slice(2)
const phone=label==='phone',denied=new Set()
const modes=['original','adx20','ema50','noBand','noDay','noFlow','both']
const local=t=>new Date(t+8*H).toISOString().slice(0,16).replace('T',' ')
const plain=new Function(source+';return V16')()
const raw={}
function recent(){
  const data={cut:1797642000000}
  for(const k of ['hour','spot','quarter','four','day']){
    raw[k]=JSON.parse(z.gunzipSync(fs.readFileSync(__dirname+'/inputs/'+k+'.json.gz')))
    data[k]=raw[k].map(b=>({t:b[0],o:+b[1],h:+b[2],l:+b[3],c:+b[4],v:+b[5],buy:+b[9]}))
  }
  data.start=plain.anchor(data.four,data.cut-7*D-Q)
  assert(data.start&&data.start>data.quarter[8].t)
  return data
}
function history(){
  const base=+zero,rows=+n
  const bytes=fs.readFileSync(0),tape=new Float64Array(bytes.buffer,bytes.byteOffset,bytes.length/8)
  assert.equal(tape.length,rows*6+rows/6)
  function bars(width){
    const list=[]
    for(let j=0;j<rows;j+=width){
      let h=-Infinity,l=Infinity,v=0,buy=0
      for(let p=6*j;p<6*(j+width);p+=6){
        h=Math.max(h,tape[p+1]);l=Math.min(l,tape[p+2]);v+=tape[p+4];buy+=tape[p+5]
      }
      list.push({t:base+j*F,o:tape[j*6],c:tape[(j+width)*6-3],h,l,v,buy})
    }
    return list
  }
  const spot=Array.from({length:rows/12},(_,j)=>({t:base+j*H,v:tape[6*rows+2*j],buy:tape[6*rows+2*j+1]}))
  const hour=bars(12)
  for(let j=3;j<spot.length;j++){
    const valid=a=>a.slice(j-3,j+1).every(x=>x.v>0&&x.buy>=0&&x.buy<=x.v)
    if(!valid(spot)||!valid(hour))denied.add(base+(j+1)*H)
  }
  return {start:+first,cut:base+F*rows,quarter:bars(3),hour,four:bars(48),day:bars(288),spot}
}
function engine(mode){
  let code=source
  function patch(old,next){
    assert.equal(code.split(old).length,2)
    code=code.replace(old,next)
  }
  // Historical V21 files only carry the spot quantities used. Reject missing flow hours.
  if(!phone)patch('[hour,H,true],[spot,H,true]','[hour,H]')
  const flow='if(h.spot*s<=0||h.perp*s<=0)'
  if(mode==='noFlow')patch(flow,'if(false)')
  else if(!phone)patch(flow,'if(denied.has(h.t)||h.spot*s<=0||h.perp*s<=0)')
  if(['adx20','both'].includes(mode))patch('if(a.adx<=25)','if(a.adx<=20)')
  if(['ema50','both'].includes(mode)){
    patch('const s=a.s;', 'const s=a.c>a.fast&&a.fast>a.medium?1:a.c<a.fast&&a.fast<a.medium?-1:0;')
  }
  if(mode==='noBand')patch('if(!a.open||a.mid!==s)','if(false)')
  if(mode==='noDay')patch("if(day?.strong===-s)return","if(false)return")
  if(['adx20','ema50','both'].includes(mode))patch('const s=a.strong,days=', 'const s=a.di,days=')
  // The existing DI agreement test guarantees a non-zero and aligned direction.
  return new Function('denied',code+';return V16')(denied)
}
async function mobile(data,frames){
  // Use the actual phone loader. Supply archived raw candles via an in-memory fetch.
  const fetch=async url=>{
    const u=new URL(url),p=u.searchParams
    const category=u.hostname==='data-api.binance.vision'?'spot':
      ({'15m':'quarter','1h':'hour','4h':'four','1d':'day'})[p.get('interval')]
    const rows=raw[category].filter(x=>x[0]>=+p.get('startTime')&&x[6]<=+p.get('endTime'))
    assert.equal(rows.length,+p.get('limit'))
    return {ok:true,json:async()=>rows}
  }
  const feed=new Function('V16','M','H','D','fetch','must','parseTime','positive',
      src('trend-feed.js','v17')+';return trendFeed')(plain,60000,H,D,fetch,assert,Number,Number)
  const r=await feed.load(data.cut)
  assert.equal(r.a.adx.toFixed(1),'18.3')
  assert(r.a.adx<r.a.prev&&r.a.strong===0&&r.d.strong===-1&&!r.live)
  assert.deepEqual(r.a,frames.at(-1).a)
  assert.deepEqual(r.h,frames.at(-1).h)
  assert.deepEqual(r.d,frames.at(-1).d)
  assert.equal(r.why,frames.at(-1).why)
  return r
}
async function main(){
  const data=phone?recent():history(),bundle={},frames=[]
  const start=phone?data.cut-7*D+Q:data.start
  for(const mode of modes){
    const model=engine(mode)
    let last=0,since=start,max=0,active=0,runs=[],at={}
    const res=model.run(data,f=>{
      if(f.t<start)return
      if(phone&&mode==='original')frames.push(f)
      const s=f.live?.s||0
      if(s)active++
      if(!s)at[f.why]=(at[f.why]||0)+1
      if(s&&!last){if(f.t>since)runs.push((f.t-since)/Q)}
      if(!s&&last)since=f.t
      last=s
    })
    if(!last)runs.push((data.cut+Q-since)/Q)
    const events=res.events.map(r=>({t:r.t,end:r.end,s:r.s,trigger:r.trigger.startsWith('突破')||r.trigger.startsWith('跌破')?'break':'retest',
        out:({'15 分钟收盘触及跟踪线':'stop','4 小时 ADX 低于 20':'weak','4 小时收盘穿越 EMA20':'ema','观察到期':'due'})[r.out]}))
    if(res.last.live){
      const v=res.last.live
      events.push({t:v.t,end:data.cut,s:v.s,trigger:v.trigger,out:'pending'})
    }
    assert(events.every(r=>Math.abs(r.s)===1&&r.out))
    bundle[mode]={events,active,runs,at,total:(data.cut-start)/Q+1,
                  last:res.last.live?.s||0,why:res.last.why}
  }
  if(phone){
    assert.equal(frames.length,672)
    const now=await mobile(data,frames)
    const history=frames.map(f=>{
      const j=(f.t-data.quarter[0].t)/Q-1,b=data.quarter[j],pre=data.quarter.slice(j-8,j)
      const {a,d,h}=f
      return {time:local(f.t),t:f.t,live:f.live?.s||0,since:f.live?local(f.live.t):'',
          phase:f.live?.phase||'',reason:f.why,asof4:local(a.t),adx:a.adx,prev:a.prev,
          c4:a.c,ema20:a.fast,ema50:a.medium,ema200:a.slow,stack:a.s,di:a.di,bb:a.open?a.mid:0,
          day:d.strong,dayAdx:d.adx,close1:h.c,ema1:h.ema,spot:h.spot,perp:h.perp,
          open:b.o,low:b.l,high:b.h,close:b.c,prevHigh:Math.max(...pre.map(x=>x.h)),prevLow:Math.min(...pre.map(x=>x.l))}
    })
    console.log(JSON.stringify({now,history,bundle}))
  }else console.log(JSON.stringify(bundle))
}
main().catch(e=>{console.error(e);process.exitCode=1})
