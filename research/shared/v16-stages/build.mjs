import fs from 'node:fs'
import path from 'node:path'
import os from 'node:os'
import {execFileSync} from 'node:child_process'
import {fileURLToPath, pathToFileURL} from 'node:url'
import assert from 'node:assert/strict'
import archive from './archive.cjs'
import replay from './replay.cjs'
const {local,git,commit,once,exposed,feed}=archive
const {recent,week}=replay
const base=path.dirname(fileURLToPath(import.meta.url))
const target=path.resolve(process.argv[2]||base)
fs.mkdirSync(target,{recursive:true})
const logic=local('stages.js')+'\n'+local('panel.js')
function offline() {
  const frames=week(),keys=Object.keys(frames[0])
  const rows=frames.map(r=>keys.map(k=>r[k]))
  const warm=recent().data.quarter.filter(b=>b.t+900000<frames[0].t).slice(-16).map(b=>b.c)
  assert.equal(warm.length,16)
  assert.equal(frames.find(r=>r.phase==='建立').t,1797400800000)
  assert.equal(frames.at(-2).fired,'突破前 8 根高点')
  const opens=recent().data.quarter.slice(-frames.length).map((b,i)=>{
    assert.equal(b.t+900000,frames[i].t)
    return b.o
  })
  const data=JSON.stringify({keys,rows,warm,opens}).replaceAll('<','\\u003c')
  const text=local('review.tpl').replace('/*PANEL*/',()=>local('panel.css'))
    .replace('/*LOGIC*/',()=>logic).replace('/*DATA*/',()=>data)
  fs.writeFileSync(path.join(target,'review.html'),text)
}
// Compile the real V15–17 tab in a disposable tree. Never rewrite a checkout
// or ship a production worker. Output is for a local research server only.
async function integrated(out) {
  const temp=fs.mkdtempSync(path.join(os.tmpdir(),'v16-stages-'))
  const cwd=process.cwd()
  try {
    execFileSync('tar',['-x','-C',temp],{input:git('-C','../../..','archive',commit,'versions/v17/src','versions/v17/scripts/binance.mjs')})
    process.chdir(path.join(temp,'versions/v17'))
    const patch=(name,fn)=>fs.writeFileSync('src/'+name,fn(fs.readFileSync('src/'+name,'utf8')))
    patch('trend.js',()=>exposed+'\n'+logic)
    patch('trend-feed.js',()=>feed)
    patch('trend-card.html',s=>once(s,'<div class="trio" id="trendFrames">',
      '<div id="trendStages" class="vs-panel" hidden></div>\n <div class="trio" id="trendFrames">'))
    patch('trend-ui.js',s=>{
      const keyed=once(s,'[r?.t,short,trend,failure,extras,!!data]','[r?.t,r?.observation,short,trend,failure,extras,!!data]')
      return once(keyed,'previous=key;',`previous=key;
  V16View.render($('trendStages'),r?.observation);`)
    })
    patch('v15.css',s=>s+'\n'+local('panel.css'))
    patch('v15.html',s=>once(s,'>V15–17<','>V15–17 研究版<'))
    const {binance,kronosWorker}=await import(pathToFileURL(path.resolve('scripts/binance.mjs')))
    fs.mkdirSync(path.join(out,'v15'),{recursive:true})
    for (const route of ['v16','v15/signals','v17']) {
      fs.mkdirSync(path.join(out,route),{recursive:true})
      fs.writeFileSync(path.join(out,route,'index.html'),binance)
    }
    fs.writeFileSync(path.join(out,'v15/kronos.js'),kronosWorker)
  } finally {
    process.chdir(cwd)
    fs.rmSync(temp,{recursive:true,force:true})
  }
}
offline()
if(process.argv.includes('--with-tabs')) await integrated(target)
