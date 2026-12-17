// Generate only local artifacts. The original deployment identity is deliberately absent.
import {fileURLToPath} from 'node:url'
import {readFileSync, mkdirSync, copyFileSync} from 'node:fs'
import {createHash} from 'node:crypto'
import {strict as assert} from 'node:assert'
const version=process.argv[2]
assert(['v15','v16','v17'].includes(version),'node versions/build.mjs v15|v16|v17')
process.chdir(fileURLToPath(new URL('./'+version+'/',import.meta.url)))
for(const d of ['worker','dist/server'])mkdirSync(d,{recursive:true})
await import('./'+version+'/scripts/emit.mjs')
const hash=createHash('sha256').update(readFileSync('worker/index.js')).digest('hex')
assert.equal(hash,readFileSync('worker.sha256','utf8').trim(),'Archive output changed')
copyFileSync('worker/index.js','dist/server/index.js')
console.log(version,'worker matches the original',hash)
