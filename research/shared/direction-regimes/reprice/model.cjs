'use strict';

const {inputs,history}=require('./source.cjs');
const {check,csv,edges}=require('../response/base.cjs');
const methods=['A','Q','B','N','D'];
const dot=(a,b)=>a.reduce((sum,v,j)=>sum+v*b[j],0);

function vector(x,model) {
  const alt=model==='D';
  const v=alt?x.dv:x.v;
  const f=alt?x.df:x.f;
  const a=alt?x.da:model==='N'?x.prior:x.a;
  const out=[1,x.g,v,f];
  if(model!=='A') out.push(a);
  if(['B','N','D'].includes(model)) out.push(Math.max(0,f)*Math.max(0,-a));
  return out;
}

// Cholesky factorization of the positive definite ridge system.
function solve(M,rhs) {
  const L=M.map(x=>x.map(()=>0));
  const y=[],beta=[];
  for (let i=0;i<M.length;i++) {
    for (let j=0;j<=i;j++) {
      let a=M[i][j];
      for (let k=0;k<j;k++) a-=L[i][k]*L[j][k];
      L[i][j]=i===j?Math.sqrt(a):a/L[j][j];
    }
    let b=rhs[i];
    for (let j=0;j<i;j++) b-=L[i][j]*y[j];
    y.push(b/L[i][i]);
  }
  for (let i=y.length-1;i>=0;i--) {
    let b=y[i];
    for (let j=i+1;j<y.length;j++) b-=L[j][i]*beta[j];
    beta[i]=b/L[i][i];
    check(Number.isFinite(beta[i]),'coefficient');
  }
  return beta;
}

function fit(data,model) {
  if(data.length<30) return [];
  const X=data.map(a=>vector(a,model));
  const M=X[0].map((_,i)=>X[0].map((__,j)=>
    X.reduce((sum,row)=>sum+row[i]*row[j],i===j?20:0)));
  const v=X[0].map((_,i)=>X.reduce((sum,row,k)=>sum+row[i]*data[k].target,i===0?2:0));
  return solve(M,v);
}

function lock(read) {
  const x=inputs(read);
  const predictions=[],blocks=[];
  for(const b of edges.slice(0,-1)) {
    const past=history(read,x,b);
    for(const d of [1,-1]) {
      const active=x.filter(z=>z.block===b && z.O===d);
      const beta={};
      for(const m of methods) {
        const train=past.filter(z=>z.O===d && (m==='D'?z.alt:z.ok));
        beta[m]=fit(train,m);
        blocks.push({block:b,from:d,model:m,n:train.length,last:train.at(-1)?.t||0,
          matured:train.length?train.at(-1).t+2220000:0,until:b-86400000,test:active.length,
          ...Object.fromEntries(Array.from({length:6},(_,i)=>['b'+i,beta[m][i]??'']))});
      }
      for (const z of active) {
        const rec={t:z.t,block:b,window:z.window,O:d};
        for(const m of methods) {
          const w=beta[m];
          const usable=w.length>0 && (m==='D'?z.alt:z.ok);
          const score=usable?dot(w,vector(z,m)):'';
          rec[m+'_score']=score;
          rec[m]=usable && score<0?-d:d;
        }
        rec.strict=z.complete?rec.B:d;
        rec.R=z.R;
        predictions.push(rec);
      }
    }
  }
  check(predictions.length===737 && blocks.length===60,'coverage');
  return {'features.csv':csv(x),'fits.csv':csv(blocks),
          'votes.csv':csv(predictions.sort((a,b)=>a.t-b.t))};
}
module.exports={lock,fit,methods,vector};
