'use strict'
const {disk,csv,parse,fit}=require('./fit.cjs')
function adjust(read=disk){
  const {models}=fit(read)
  const logit=p=>Math.log(p/(1-p))
  const diff=logit(models.jointUp.n/1349)-logit(models.jointDown.n/1349)
  return parse(read('pd12-persistence/frozen.csv')).map(r=>({venue:r.venue,t:r.t,
    adjusted:Math.sign(logit(r.jointUp)-logit(r.jointDown)-diff)||r.wick}))
}
module.exports={adjust}
if(require.main===module)process.stdout.write(csv(adjust()))
