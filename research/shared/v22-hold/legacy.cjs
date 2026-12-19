// Reuse only the archived pure calculations. Never run the web apps or Muse clients.
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const cp = require('node:child_process')
const {gunzipSync} = require('node:zlib')
const [checkout,output] = process.argv.slice(2).map(x=>path.resolve(x))
const git = (...args)=>cp.execFileSync('git',args,{cwd:checkout,encoding:'utf8'}).trim()
assert.equal(git('rev-parse','HEAD'),'24c949d38e00ae6fd6a97fd3a777c15f384f30eb')
assert.equal(git('diff','--name-only','HEAD','--','versions','research'),'')
const ver = path.join(checkout,'versions')
const {fn,load,src} = require(path.join(ver,'v17/study/features.cjs'))
const {V16,input} = require(path.join(ver,'v16/study/data.cjs'))
assert.equal(src('muse-v15.txt'),fs.readFileSync(path.join(ver,'v15/src/muse-v15.txt'),'utf8'))
const F=300000,H=3600000,D=288,N=365*D,T=Date.UTC(2025,11,16),end=N+3*D
const stamp=i=>T+(i+1)*F
const dest = path.join(__dirname,'inputs')
function rows(k,kind,m) {
  const list=fs.readdirSync(dest).filter(name=>name.startsWith(k+'-'+kind+'-'+m+'-')).sort()
  const values=list.flatMap(name=>{
    const z=JSON.parse(gunzipSync(fs.readFileSync(path.join(dest,name))))
    if (k==='okx') {
      assert.equal(z.code,'0'); assert(z.data.every(x=>x.at(-1)==='1'))
      return z.data.reverse()
    }
    return z
  })
  assert.equal(values.length,4320/m)
  return values.map((r,i)=>{
    assert.equal(+r[0],T+N*F+i*m*60000)
    return r.map(Number)
  })
}
function sum(bars,step) {
  const out=[]
  for(let i=0;i<bars.length;i+=step) {
    const a=bars.slice(i,i+step)
    const total=name=>a.reduce((s,b)=>s+b[name],0)
    out.push({t:a[0].t,o:a[0].o,c:a.at(-1).c,h:Math.max(...a.map(b=>b.h)),l:Math.min(...a.map(b=>b.l)),
              v:total('v'),q:total('q'),buy:total('buy')})
  }
  return out
}
function run16(added) {
  const spot=rows('bn','spot',60).map(r=>({t:r[0],o:r[1],h:r[2],l:r[3],c:r[4],v:r[5],q:r[7],buy:r[9]}))
  const full={...input,cut:T+end*F,spot:input.spot.concat(spot)}
  for(const [name,m] of Object.entries({quarter:3,hour:12,four:48,day:288}))
    full[name]=input[name].concat(sum(added,m))
  const frames=[]
  V16.run(full,r=>{
    if(r.t>=T+275*D*F) frames.push({i:(r.t-T)/F-1,t:r.t,s:r.live?.s||0,
      started:r.live?.t===r.t?r.live.s:0,why:r.live?.phase||r.why,adx4:r.a.adx,strong:r.a.strong})
  })
  fs.writeFileSync(path.join(output,'trend.json'),JSON.stringify(frames))
}
fs.mkdirSync(output)
for(const k of ['bn','okx']) {
  const {xs,hs}=load(k)
  const idx=rows(k,'idx',5),mark=rows(k,'mark',5)
  const bars=rows(k,'swap',5).map((r,i)=>{
    const [t,o,h,l,c]=r,v=r[k==='bn'?5:6],q=r[7],buy=k==='bn'?r[9]:null
    return {t,o,h,l,c,v,q,buy,index:idx[i][4],mark:mark[i][4],ofi:k==='bn'?(2*buy-v)/v:null}
  })
  for(const bar of bars) {
    let vol=0
    for(let n=1;n<=20;n++) vol+=xs[xs.length-n*D].v
    bar.rvol=bar.v*20/vol
    xs.push(bar)
  }
  if(k==='bn')run16(bars)
  hs.push(...sum(bars,12))
  const hh=fn.trends(hs,hs.length)
  const model = JSON.parse(src('v17-'+k+'.json'))
  assert.equal(model.venue,k);assert.equal(model.version,'17.1')
  const start=275*D
  assert(model.trainedThrough<T+start*F)
  const tape=fn.tape14(xs,hh,start-6,fn.MODEL)
  const records=[]
  for(let i=start;i<end;i++) {
    const r=tape[i],s=r.call,t=stamp(i),hour=hh.get(Math.floor(t/H)*H)
    const radar=!s&&!tape.slice(i-6,i).some(f=>f.call)?r.radar:0
    const row={i,t,price:xs[i].c,adx:hour.adx,signal:s,radar,why:r.why}
    if(s||radar||i%997===0) {
      // Recreate the call with the future removed, including the original six-bar silence.
      const closed=fn.trends(hs.slice(0,Math.floor((i+1)/12)),3)
      assert.deepEqual(fn.tape14(xs.slice(0,i+1),closed,i,fn.MODEL)[i],r)
    }
    if(s&&i+1<end) {
      const limit=fn.levels(xs[i],{sigma:r.sigma},.1,s).limit,at=t+F
      const h=hh.get(Math.floor(at/H)*H)
      const f=fn.V17.extract(xs,i,s,limit,h,k)
      const check=fn.V17.decide(f,model)
      const prior=fn.trends(hs.slice(0,Math.floor((i+2)/12)),1).get(Math.floor(at/H)*H)
      const frozen=fn.V17.extract(xs.slice(0,i+2),i,s,limit,prior,k)
      assert.deepEqual(f,frozen)
      assert.equal(f.at,at)
      Object.assign(row,{at,ref:f.reference,env:f.environment,limit,pass:check.pass,
        risk:check.risk,shape:check.shape,dir:check.dir})
    }
    records.push(row)
  }
  fs.writeFileSync(path.join(output,k+'.json'),JSON.stringify(records))
  console.log(k,records.length,'frames checked')
}
