// Extract the shared indicator functions verbatim. Do not extract BTC coefficients.
const {archived}=require('../v16-stages/archive.cjs')
const intraday=archived('muse-v15.txt'),trend=archived('trend.js')
const cut=(s,a,b)=>{
  const i=s.indexOf(a),j=s.indexOf(b,i+1)
  if(i<0||j<i)throw Error(a)
  return s.slice(i,j)
}
module.exports=[
  cut(intraday,'function shortDmi','const M=60000'),
  cut(intraday,'function swing','function score'),
  "const must=ok=>{if(!ok)throw Error('指标预热不足')};",
  'const V16=(()=>{',
  cut(trend,'const avg=','const floor='),
  cut(trend,'function trigger','function gate'),
  cut(trend,'function trail','function run'),
  'return {features,trigger,trail,ema}})();'
].join('\n')
