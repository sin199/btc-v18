// Generate a static, single-export ES module from the pinned public-market routines.
// Only this build reads Git. No page, credentials, persistence or enhanced models.
const assert = require('node:assert/strict')
const {execFileSync} = require('node:child_process')
const {writeFileSync} = require('node:fs')
const {join} = require('node:path')
const commit = '24c949d38e00ae6fd6a97fd3a777c15f384f30eb'
function source(file) {
  try {
    return execFileSync('git',['show',commit+':versions/v17/src/'+file],
      {cwd:__dirname,encoding:'utf8',maxBuffer:16*1024*1024})
  } catch { throw Error('Cannot read archived source '+file) }
}
function cut(text, start, end) {
  const i = text.indexOf(start), j = text.indexOf(end,i+1)
  assert(i>=0 && j>i, start)
  return text.slice(i,j)
}

function originals() {
  const v15 = source('muse-v15.txt')
  const api = source('binance.js')
  const fixed = name => JSON.stringify(JSON.parse(source(name)))
  return [
    "const MARKET='BTCUSDT';",
    cut(v15,'const MODEL=','const SEED='),
    'const SEED='+fixed('binance-volume.json')+';',
    cut(v15,'function shortDmi','const PATHS='),
    cut(v15,'function parseTime','function candles'),
    cut(v15,'function combine','function ofiFor'),
    cut(api,'const apiRoot=','function book10')
      .replace(/,depth:'盘口'/,'').replace(/^.*if\(key==='depth'\).*$/m,'')
      .replace("key==='depth'?3000:8500",'8500'),
    api.slice(api.indexOf('async function calibrate')),
    cut(source('display.js'),'function inspect','function price'),
    source('v17.js'),'const pullModel='+fixed('v17-bn.json')+';',
    source('trend.js'),
    cut(source('trend-feed.js'),'const trendFeed=','async function risk').trimEnd(),
    'return {load}\n})();'
  ].join('\n').replaceAll('await fetch(', 'await fetcher(')
}

async function readLegacy(fetcher=fetch) {
  /* INSERT ORIGINALS */

  const offset = await calibrate()
  must(Math.abs(offset)<30000,'币安与设备时间偏差过大')
  const now = () => Math.floor(Date.now()+offset)
  const cut = Math.floor(now()/F)*F, quarter = cut-cut%(3*F)

  // Fill the original relative-volume cache in batches of at most 864 bars.
  // Each UTC day outside the archive is still a full 288-bar public series.
  async function fastFeed() {
    const end = Math.floor((cut-F)/D)
    const tasks = []
    for (let i=end-21; i<end;) {
      if (volumeDay(i)) { i++; continue }
      const start = i
      while (i<end && i<start+3 && !volumeDay(i)) i++
      const stop = i*D, count = (i-start)*288
      tasks.push(readBinance('hist-swap-'+stop+'-'+count).then(raw => {
        const bars = candles(raw,stop,F,count,'swap')
        for (let j=0; j<count; j+=288)
          slotCache.set(start+j/288,bars.slice(j,j+288).map(b=>b.v))
      }))
    }
    await Promise.all(tasks)
    return feedBars(cut)
  }

  const [fast,slow] = await Promise.allSettled([fastFeed(),trendFeed.load(quarter)])
  const data = fast.value, trend = slow.value
  if (trend && data)
    must(trend.t===quarter && data.xs.at(-1-(cut-quarter)/F)?.c===trend.c,'不同周期收盘不一致')

  const empty = {signalTime:null,signalPrice:null,entryTime:null,entry:null,due:null,stop:null}
  const paused = (version,t,why) => ({version,t,side:null,why,...empty,last:null})
  function details(r,version) {
    if (!r) return empty
    const reviewed = version==='V17'
    const signalTime = reviewed ? r.at : r.t
    const entryTime = signalTime+F
    const entry = data?.xs.find(x=>x.t===entryTime)?.o ?? null
    return {side:r.s,signalTime,signalPrice:reviewed?r.reference:r.price,
      entryTime,entry,due:r.due,stop:r.stop??r.limit}
  }

  function quick(version,active,why,rows) {
    const reviewed = version==='V17'
    let last = null
    for (const r of rows) {
      if (reviewed && !r.pass) continue
      const exitTime = r.lost || r.due
      const d = details(r,version)
      if (exitTime>cut || exitTime<=d.entryTime) continue
      const exit = data.xs.find(x=>x.t+F===exitTime).c
      last = {...d,exitTime,exit,exitWhy:r.lost?'已触及失效线':'观察到期'}
      break
    }
    return {version,t:cut,side:0,why,...details(active,version),last}
  }

  let v15 = paused('V15',cut,'五分钟行情待核验')
  let v17 = paused('V17',cut,'五分钟行情待核验')
  let v16 = paused('V16',quarter,'趋势行情待核验')
  if (data) {
    try {
      const {active:r,rows,last:f} = inspect(data)
      const why = r ? (r.reverse?'反转警告':r.fade?'动能减弱':r.why) :
        rows[0]?.lost && rows[0].due>=cut ? '已触及失效线' : f.s?'等新触发':f.why
      v15 = quick('V15',r,why,rows)

      v17.why = '主动量或复核数据待核验'
      must(data.xs.slice(-3).every(b=>Number.isFinite(b.ofi) && Math.abs(b.ofi)<=1))
      const scans = V17.scan(data.xs,data.hs,rows,pullModel,'bn')
      const cur = scans[0]?.due>cut ? scans[0] : null
      const review = !cur?'等 V15 触发':cur.lost?'已经失效':
        cur.phase==='等待复核'?'等下一根收盘':cur.shape
      v17 = quick('V17',cur?.active?cur:null,review,scans)
    } catch {
      // A failed V17 review leaves an already validated V15 result intact.
    }
  }
  if (trend) {
    const {live,ended} = trend
    const last = ended && ended.end>ended.t+F ? {...details(ended,'V16'),
      exitTime:ended.end,exit:ended.exit,exitWhy:ended.out} : null
    v16 = {version:'V16',t:quarter,side:0,why:live?.phase||trend.why,
      ...details(live,'V16'),last}
    // V16 may start before the short models' lookback. A missing entry
    // remains unpriced, never replaced by a signal close or a live quote.
    await Promise.all([v16,last].map(async item => {
      if (!item?.entryTime || item.entry!==null || item.entryTime+F>cut) return
      try {
        const end = item.entryTime+F
        const raw = await readBinance('hist-swap-'+end+'-1')
        item.entry = candles(raw,end,F,1,'swap')[0].o
      } catch { /* Keep the trend decision, omit only its paper fill. */ }
    }))
  }

  const raw = await readBinance('trade')
  const asOf = now(), q = tick(raw,asOf,cut)
  must(asOf>=cut && asOf<cut+F,'跨越收盘，重新核验')
  if (data) validateSnap({...data,q,at:asOf})
  else if (trend) must(Math.abs(q.price/trend.c-1)<.05,'报价与收盘价差异过大')
  return {asOf,price:q.price,models:[v15,v16,v17]}
}

function build() {
  const code = 'export '+readLegacy.toString().replace('/* INSERT ORIGINALS */',()=>originals())
  assert(!/\b(eval|Function|localStorage|document|window|KEY|Notification|Muse|WebSocket)\b/.test(code))
  return '// Generated by build-legacy.cjs from '+commit+'.\n'+code+'\n'
}
module.exports = {build}
if (require.main===module) writeFileSync(join(__dirname,'public/legacy.mjs'),build())
