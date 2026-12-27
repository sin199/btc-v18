'use strict';
const {parse,match,count,insist,rebuild}=require('./audit_model.cjs');
const {verifyScores,verifyDelivery,verifyWaves}=require('./audit_grade.cjs');

function resample(data,files) {
  const records=parse(files['paired.csv']);
  const main=data.filter(x=>x.window==='primary');
  const controls=['long','short','move15','reverse15','move1','reverse1','follow','fade','R'];
  const labels=['O','A','Q','N','simple'];
  const names=['B',...labels.slice(0,4),...controls];
  const calendar=Array.from({length:30},(_,i)=>{
    const key=new Date(Date.UTC(2023,i+11,1)).toISOString().slice(0,7);
    return main.filter(x=>x.mm===key);
  });
  const weights=[];
  let seed=27122619n;
  for(let i=0;i<20000;i++) {
    const v=new Int16Array(30);
    for(let j=0;j<30;j++) {
      seed=BigInt.asUintN(32,seed^(seed<<13n));
      seed^=seed>>17n;
      seed=BigInt.asUintN(32,seed^(seed<<5n));
      v[Number((seed*30n)>>32n)]++;
    }
    weights.push(v);
  }
  let sample=true,accuracy=true,fast=true,slow=true;
  insist(main.length===603 && records.length===10,'primary and intervals');
  const lower=(z,p)=>{
    const pos=19999*p, a=Math.floor(pos);
    return (1-pos+a)*z[a]+(pos-a)*z[a+1];
  };
  for(const lag of [180,360]) {
    const correct=(x,m)=>x[m]===Math.sign(x[lag].end-x[lag].entry) && x[m]!==0;
    const countModel=m=>count(main,x=>correct(x,m));
    const best=controls.reduce((m,k)=>countModel(k)>countModel(m)?k:m);
    for (const d of [0,1,-1]) {
      const g=main.filter(a=>d===0 || a.B===d);
      if(g.length<(d?100:600)) sample=false;
      if(count(g,x=>correct(x,'B'))<Math.ceil(g.length*7/10)) accuracy=false;
    }
    const chunks=calendar.map(g=>[g.length,...names.map(m=>count(g,x=>correct(x,m)))]);
    const values=labels.map(()=>[]);
    for (const w of weights) {
      const hits=new Int32Array(1+names.length);
      for(let i=0;i<30;i++) if(w[i])
        for(let j=0;j<hits.length;j++) hits[j]+=w[i]*chunks[i][j];
      values.forEach((z,j)=>{
        const base=j===4?Math.max(...hits.slice(6)):hits[j+2];
        z.push((hits[1]-base)/hits[0]);
      });
    }
    for (const [i,k] of labels.entries()) {
      const ref=k==='simple'?best:k;
      const z=values[i].sort((a,b)=>a-b);
      const low=lower(z,.005),high=lower(z,.995);
      const diff=countModel('B')-countModel(ref);
      match(records.find(a=>a.lag===lag && a.against===k),
        {n:603,right:countModel('B'),reference:countModel(ref),best:ref,difference:diff/603,
         low,high,trials:weights.length,level:.99});
      if(lag===180 && low<=0) fast=false;
      if(lag===360 && diff<=0) slow=false;
    }
  }
  const expected={count:sample,direction:accuracy,fast,slow,pass:sample && accuracy && fast && slow};
  match(JSON.parse(files['decision.json']),expected);
  return {paired:records.length,draws:weights.length,decision:expected};
}

function audit(input,locked,results) {
  const {out,report}=rebuild(input,locked);
  return JSON.stringify({...report,...verifyScores(out,results),...verifyDelivery(out,results),
    waves:verifyWaves(out,results,input),...resample(out,results)},null,2)+'\n';
}
module.exports={audit,resample};
