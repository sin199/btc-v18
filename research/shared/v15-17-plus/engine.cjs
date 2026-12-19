// Build the public-market parts of the archived Binance page in isolation.
// No account, notifications, worker, original localStorage, or Muse configuration.
const fs=require('node:fs')
const assert=require('node:assert/strict')
const {createHash}=require('node:crypto')
const {archived,feed,exposed,local:prior}=require('../v16-stages/archive.cjs')
const local=file=>fs.readFileSync(__dirname+'/'+file,'utf8')
const v15=archived('muse-v15.txt')
function cut(text,a,b) {
  const i=text.indexOf(a),j=text.indexOf(b,i+1)
  assert(i>=0 && j>i)
  return text.slice(i,j)
}
const volume=archived('binance-volume.json')
assert.equal(createHash('sha256').update(volume).digest('hex'),
  '43044a92b20ef441c3026200d8586b9ca8a1b796b90bdfdd676c92cf83bceb68')
const code=[
  "const Engines=(()=>{",
  "const MARKET='BTCUSDT';",
  cut(v15,'const MODEL=','const SEED='),'const SEED='+volume+';',
  cut(v15,'function shortDmi','const PATHS='),
  cut(v15,'function parseTime','function candles'),
  cut(v15,'function combine','function ofiFor'),
  archived('binance.js'),
  cut(archived('display.js'),'function inspect','function price'),
  archived('v17.js'),'const pullModel='+archived('v17-bn.json')+';',
  exposed,prior('stages.js'),feed,local('rules.js'),
  'return {feedBars,compute,combine,rvolSeries,volumeDay,live,readBinance,inspect,V17,pullModel,trendFeed,clock:calibrate}',
  '})();'
].join('\n')
assert(!code.includes('const KEY=')&&!code.includes('localStorage'))
module.exports={local,code,create:(fetch=global.fetch)=>new Function('fetch',code+';return Engines')(fetch)}
