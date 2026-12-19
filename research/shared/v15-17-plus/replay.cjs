const fs=require('node:fs'),assert=require('node:assert/strict')
const {gunzipSync}=require('node:zlib')
const {createHash}=require('node:crypto')
const {local,create}=require('./engine.cjs')
const {recent,replay}=require('../v16-stages/replay.cjs')
const F=300000,H=12*F,Q=3*F
function inputs() {
  const {data,raw}=recent()
  for(const k of ['swap','idx','mark']) raw[k]=[]
  for(const line of local('inputs/sources.csv').trim().split('\n').slice(1)){
    const [file,k,start,n,url,sha]=line.split(',')
    const blob=gunzipSync(fs.readFileSync(__dirname+'/inputs/'+file))
    assert.equal(createHash('sha256').update(blob).digest('hex'),sha)
    const bars=JSON.parse(blob)
    assert.equal(bars.length,+n)
    bars.forEach((b,i)=>assert(b[0]===+start+i*F && b[6]===b[0]+F-1))
    raw[k].push(...bars)
  }
  return {data,raw}
}
async function backtest(){
  const e=create(()=>{throw Error('offline')})
  const {data,raw}=inputs()
  const frames=replay(data,data.cut-2016*F)
  const rows=[]
  const prices=raw.swap.map(b=>[b[0]+F,+b[4]])
  const byDay=async k=>{
    const d=+k.slice(1)
    return raw.swap.filter(x=>Math.floor(x[0]/86400000)===d)
  }
  for(let n=260;n<=raw.swap.length;n++){
    const cut=raw.swap[n-1][0]+F
    const src={hour:raw.hour.filter(h=>h[0]+H<=cut).slice(-180)}
    for(const k of ['swap','idx','mark']) src[k]=raw[k].slice(n-260,n)
    const z={...e.combine(src,cut),cut}
    await e.rvolSeries(z.xs,byDay)
    const trend=frames[Math.floor((cut-frames[0].t)/Q)]
    const row=e.compute(z,trend)
    assert.equal(row.t,cut)
    assert(cut>e.pullModel.trainedThrough)
    rows.push(row)
  }
  assert.equal(rows.length,2017)
  assert.equal(rows.at(-1).t,1797642000000)
  return {rows,prices}
}
module.exports={inputs,backtest}
if(require.main===module) backtest().then(({rows})=>{
  console.log(rows.at(-1))
  for(const k of ['a','b'])console.log(k,[0,1,2].map(j=>rows.slice(1).filter(x=>x[k][j]).length))
})
