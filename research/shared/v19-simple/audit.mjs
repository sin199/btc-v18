// node audit.mjs <generated dist> <new output directory>
import {readFileSync as read,mkdirSync,writeFileSync as write} from 'node:fs'
import {gunzipSync} from 'node:zlib'
import assert from 'node:assert/strict'
import {resolve} from 'node:path'
const dist=resolve(process.argv[2]),out=resolve(process.argv[3])
const {F}=await import(dist+'/v18/engine.mjs')
const {decide}=await import(dist+'/onset.mjs')
const {H,callAt,playback,result,rolling,summarize}=await import(dist+'/direction.mjs')
const {netBP}=await import(dist+'/v18/review.mjs')
const settings=JSON.parse(read(dist+'/models.json'))
const rows=[],results=[],gates=[]
const iso=t=>new Date(t).toISOString()
mkdirSync(out)
for(const k of ['bn','okx']){
  const data=type=>JSON.parse(gunzipSync(read(new URL('./audit-d1/inputs/'+k+'-'+type+'.json.gz',import.meta.url))))
  const m=JSON.parse(read(dist+'/v18/'+k+'.json')),p=settings[k]
  const swap=data('swap'),idx=data('idx'),mark=data('mark')
  const bars=swap.map((r,i)=>{
    assert.equal(r[0],p.start+(i-288)*F)
    assert(r[0]===idx[i][0]&&r[0]===mark[i][0])
    return [...r,idx[i][4],mark[i][4]]
  })
  assert.equal(bars.length,1025)
  const htf=[H,4*H].map(step=>bars.filter(r=>r[0]>=p.start&&(r[0]+F)%step===0)
    .map(r=>[r[0]+F-step,...r.slice(1)]))
  const end=bars.at(-1)[0]+F
  const tested=playback(m,p,bars,htf)
  const d={bars:bars.slice(-289).map((r,i)=>i<276?r.slice(0,7):r),end,htf}
  const recent=await rolling(m,p,d,async(venue,type,t,n)=>data(type).filter(r=>r[0]<t).slice(-n))
  assert.deepEqual(recent,tested.slice(-288))
  let last=0
  for(let i=288;i<bars.length;i++){
    const window=bars.slice(i-288,i+1)
    const r=callAt(m,p,window,htf)
    const q=decide(m,p,{bars:window,htf,end:r.end},last)
    assert.equal(r.long,q.long);assert.equal(r.short,q.short)
    if(q.side)last=r.end
    gates.push({venue:k,utc:iso(r.end),long:r.long,short:r.short,cut:r.cut,raw:r.alert,afterCooldown:q.side,
      direction:r.side,settled:i+12<bars.length})
    if(i+12>=bars.length)continue
    const v=tested[i-288]
    assert.equal(r.side,v.side)
    const a=result(v)
    if(a)assert.equal(a.correct,a.gross>0)
    rows.push({venue:k,utc:iso(v.end),hourly:v.end%H===0,side:v.side,entry:v.entry,finish:v.finish,
      correct:a?.correct,gross:a?.gross,net:a?.net,raw:v.alert})
  }
  const calls=gates.filter(r=>r.venue===k)
  const peak=calls.reduce((a,r)=>Math.max(a,r.long,r.short),0)
  console.log(k,calls.length,'raw',calls.filter(r=>r.raw).length,'confirmed',calls.filter(r=>r.afterCooldown).length,
    'max',peak,'threshold',p.cut)
  for(const [period,set] of Object.entries({sinceStart:tested,last24:recent,onHour:recent.filter(r=>r.end%H===0),
      below:tested.filter(r=>!r.alert)})){
    for(const side of [0,1,-1]){
      const part=set.filter(r=>!side||r.side===side)
      const summary=summarize(part)
      if(!side)console.log(period,JSON.stringify(summary))
      for(const delay of [0,5,10]){
        let net=0,right=0,wins=0
        for(const r of part.filter(r=>r.side)){
          const entry=bars[(r.end-p.start)/F+288+delay/5][1]
          const v=netBP(entry,r.finish,r.side,5,2)
          net+=v;right+=Number((r.finish-entry)*r.side>0);wins+=Number(v>0)
        }
        const {n,ties}=summary
        if(delay===5&&n){assert.equal(right,summary.correct);assert.equal(wins,summary.wins);assert(Math.abs(net/n-summary.net)<1e-9)}
        results.push({venue:k,period,side,delay,n,ties,right,wins,net_bp:n?net/n:null})
      }
    }
  }
}
for(const [name,table] of Object.entries({gates,rows,results})){
  const header=Object.keys(table[0])
  write(out+'/'+name+'.csv',[header.join(','),...table.map(r=>header.map(h=>r[h]??'').join(','))].join('\n')+'\n')
}
