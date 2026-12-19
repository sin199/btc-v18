// Build the same public/ tree for a dependency-free, single-module Sites Worker.
import {readFileSync,readdirSync,writeFileSync} from 'node:fs'
import {dirname,resolve,extname} from 'node:path'
import {fileURLToPath} from 'node:url'

const root=dirname(fileURLToPath(import.meta.url))
const read=file=>readFileSync(resolve(root,file),'utf8')
const types={'.css':'text/css','.html':'text/html','.mjs':'text/javascript','.svg':'image/svg+xml','.json':'application/json'}
const files={}
for(const name of readdirSync(resolve(root,'public')).sort()){
  const mime=types[extname(name)]
  if(!mime||!/^[-a-z0-9.]+$/.test(name))throw new Error('Unexpected asset '+name)
  files['/'+name]=[mime,read('public/'+name)]
}
const feed=read('public/feed.mjs').replace('export async function fetchFeed','async function fetchFeed')
const legacy=read('public/legacy.mjs').replace('export async function readLegacy','async function readLegacy')
const server=read('server.mjs').replace("import {readLegacy} from './public/legacy.mjs'",'').replace("import {fetchFeed} from './public/feed.mjs'",'').replace('export function makeServer','function makeServer')
const code=legacy+'\n'+feed+'\n'+server+'\nexport default makeServer('+JSON.stringify(files)+')\n'
if(!process.argv[2])throw new Error('Pass a new Worker module output path')
writeFileSync(process.argv[2],code,{flag:'wx'})
