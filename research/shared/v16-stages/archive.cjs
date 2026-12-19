const {execFileSync} = require('node:child_process')
const fs = require('node:fs')
const assert = require('node:assert/strict')
const commit = '24c949d38e00ae6fd6a97fd3a777c15f384f30eb'
const git = (...args) => execFileSync('git',args,{cwd:__dirname,maxBuffer:32*1024*1024})
const archived = file => git('show',commit+':versions/v17/src/'+file).toString()
const local = file => fs.readFileSync(__dirname+'/'+file,'utf8')
const source = archived('trend.js')
assert.equal(source,git('show',commit+':versions/v16/src/trend.js').toString())
function once(s, old, next) {
  assert.equal(s.split(old).length,2,old)
  return s.replace(old,()=>next)
}
// Expose the original private trigger, without reimplementing the price rule.
const exposed = once(source,'return {run,anchor,','return {trigger,run,anchor,')
const stages = new Function(local('stages.js')+';return V16Stages')()
const rawModel = new Function(source+';return V16')()
const model = new Function(exposed+';return V16')()
const feed = once(archived('trend-feed.js'),
  'return V16.run({quarter,hour,spot,four,day,cut,start}).last',
  `const r=V16.run({quarter,hour,spot,four,day,cut,start}).last;
  return {...r,observation:V16Stages.read(r,quarter.slice(-9),V16.trigger)}`)
module.exports = {commit,git,archived,local,once,exposed,stages,rawModel,model,feed}
