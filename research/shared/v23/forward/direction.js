// Same binary heads as model.py. No entry or path scores.
function predict(m,bars){
 const x=features(bars,m.features)
 function prob(head){
  let z=head.bias[0]
  if(head.coef){
   for(let j=0;j<x.length;j++)z+=head.coef[0][j]*(x[j]-head.mean[j])/head.scale[j]
  }else{
   for(const tree of head.trees[0]){
    let i=0
    for(let depth=0;depth<3;depth++){
     const [j,cut,left,right]=tree[i]
     i=x[j]<=cut?left:right
    }
    z+=tree[i][4]
   }
  }
  if(!Number.isFinite(z))throw Error('模型数值异常')
  return 1/(1+Math.exp(-z))
 }
 const scores=m.heads.map(pair=>pair.map(prob))
 return {scores,directions:scores.map(([a,b])=>a+b>1?1:-1),
         agreement:scores.map(([a,b])=>(a>.5)===(b>.5))}
}
function result(row,j,q,received){
 const due=row.issued+[30,45,60][j]*60000
 if(received<due)return null
 if(received>due+15000)return {missing:true}
 if(!q||q.t<due||q.t>received||!(q.price>0&&Number.isFinite(q.price)))return null
 return {t:q.t,price:q.price,received,correct:row.directions[j]*(q.price-row.price)>0}
}
