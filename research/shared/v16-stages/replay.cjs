const fs = require('node:fs')
const z = require('node:zlib')
const assert = require('node:assert/strict')
const {createHash} = require('node:crypto')
const {local,stages,rawModel,model} = require('./archive.cjs')
const H = 3600000, Q = H/4, D = H*24
const folder = '../v16-gates/'
function recent() {
  const data = {cut:1797642000000}, raw = {}
  for (const line of local(folder+'inputs/sources.csv').trim().split(/\r?\n/).slice(1)) {
    const [name,n,end,url,sha] = line.split(',')
    const b = z.gunzipSync(fs.readFileSync(__dirname+'/'+folder+'inputs/'+name+'.json.gz'))
    assert.equal(createHash('sha256').update(b).digest('hex'),sha)
    raw[name] = JSON.parse(b)
    assert.equal(raw[name].length,+n)
    assert.equal(raw[name].at(-1)[6]+1,+end)
    data[name] = raw[name].map(b=>({t:b[0],o:+b[1],h:+b[2],l:+b[3],c:+b[4],v:+b[5],buy:+b[9]}))
  }
  data.start = rawModel.anchor(data.four,data.cut-7*D-Q)
  assert(data.start)
  return {data,raw}
}
function year() {
  const [base,start] = process.argv.slice(3).map(Number)
  const input = fs.readFileSync(0)
  const tape = new Float64Array(input.buffer,input.byteOffset,input.length/8)
  const n = tape.length*6/37
  assert.equal(n,365*288)
  function bars(width) {
    const out = []
    for (let j=0;j<n;j+=width) {
      let h=-Infinity,l=Infinity,v=0,buy=0
      for (let p=j*6;p<(j+width)*6;p+=6) {
        h=Math.max(h,tape[p+1]); l=Math.min(l,tape[p+2])
        v+=tape[p+4]; buy+=tape[p+5]
      }
      out.push({t:base+j*300000,o:tape[j*6],h,l,c:tape[(j+width)*6-3],v,buy})
    }
    return out
  }
  const hour=bars(12)
  // V16 uses only t, v, buy from the spot series. The reference tape contains
  // no spot OHLC. Validate only its real quantities instead of inventing prices.
  const spot=hour.map(({t},i)=>({t,v:tape[n*6+i*2],buy:tape[n*6+i*2+1]}))
  for (const b of spot) assert(b.v>0 && b.buy>=0 && b.buy<=b.v)
  return {start,cut:base+n*300000,quarter:bars(3),hour,spot,day:bars(288),four:bars(48)}
}
function replay(data,first=data.start,isYear=false) {
  const {once,exposed,archived} = require('./archive.cjs')
  const quantities = code => new Function(once(code,'[hour,H,true],[spot,H,true]','[hour,H,true]')+';return V16')()
  const orig = isYear ? quantities(archived('trend.js')) : rawModel
  const panel = isYear ? quantities(exposed) : model
  const base=[],rows=[]
  const left=orig.run(data,r=>base.push(r))
  const right=panel.run(data,r=>{
    assert.deepEqual(r,base[(r.t-data.start)/Q])
    if (r.t<first) return
    const i=(r.t-data.quarter[0].t)/Q
    const x=stages.read(r,data.quarter.slice(i-9,i),panel.trigger)
    assert(x && x.official===(r.live?.s||0))
    assert.equal(x.level===3,!!r.live)
    rows.push(x)
  })
  assert.deepEqual(left,right)
  assert.equal(rows.length,(data.cut-first)/Q+1)
  return rows
}
function week() {
  const {data}=recent()
  const rows=replay(data,data.cut-7*D+Q)
  const ref=local(folder+'results/recent.csv').trim().split(/\r?\n/).slice(1)
  assert.equal(rows.length,672)
  assert.equal(ref.length,rows.length)
  rows.forEach((r,i)=>{
    const [,t,live,since,phase,reason]=ref[i].split(',')
    assert.deepEqual([r.t,r.official,r.phase,r.why],[+t,+live,phase,reason])
  })
  return rows
}
if (require.main===module) {
  const history=process.argv[2]==='year'
  const rows=history?replay(year(),undefined,true):week()
  const keys=['t','level','side','official']
  console.log(keys.join(','))
  for (const r of rows) console.log(keys.map(k=>r[k]).join(','))
}
module.exports={recent,replay,week}
