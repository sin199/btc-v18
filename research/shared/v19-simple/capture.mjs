// Public-only inputs for the fixed post-release audit. Reproduction itself is offline.
import {writeFileSync,mkdirSync} from 'node:fs'
import {gzipSync} from 'node:zlib'
import {resolve} from 'node:path'
import assert from 'node:assert/strict'
const out=resolve(process.argv[3])
const {page}=await import(resolve(process.argv[2])+'/direction.mjs')
const F=300000,start=Date.UTC(2026,11,15),end=Date.UTC(2026,11,18,13,25)
assert(Date.now()>end)
mkdirSync(out)
for(const k of ['bn','okx']){
  const table={}
  for(const type of ['swap','idx','mark']){
    let rows=[]
    for(let t=end;t>start;){
      const count=Math.min(300,(t-start)/F)
      const chunk=await page(k,type,t,count)
      rows=chunk.concat(rows)
      t-=count*F
    }
    table[type]=rows
    writeFileSync(out+'/'+k+'-'+type+'.json.gz',gzipSync(JSON.stringify(rows),{level:9}))
    console.log(k,type,rows.length)
  }
}
