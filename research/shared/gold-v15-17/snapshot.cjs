const fs=require('node:fs'),assert=require('node:assert/strict')
const {execFile}=require('node:child_process'),run=require('node:util').promisify(execFile)
const {Gold}=require('./engine.cjs')
const weights=require('./weights.json')
const f=new Function(fs.readFileSync(__dirname+'/feed.js','utf8')+';return Feed')()
async function main(){
  const tape=await f.collect(async url=>{
    const {stdout}=await run('curl',['-fsS','--retry','2','--max-time','20',url],{maxBuffer:512*1024})
    return stdout
  },Date.now())
  assert(f.fresh(tape,Date.now()),'stale quote')
  const frames=Gold.run(tape,weights)
  console.log(frames.length,frames.at(-1),new Date(frames.at(-1).t))
  fs.writeFileSync(process.argv[2],JSON.stringify(tape)+'\n',{flag:'wx'})
}
main()
