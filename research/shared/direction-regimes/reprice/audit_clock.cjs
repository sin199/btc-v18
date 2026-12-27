'use strict';
const {parse,match,insist,index,count}=require('./audit_model.cjs');
const keys=['EE','LE','EL','LL','BE','BL'];
const fields=['entry','exit','modelE','modelL'];
function verifyOne(a,from,how) {
  const to=from+60;
  const row={};
  for (const k of keys) {
    const sign=k[0]==='B'?a.B:a.O;
    const p=a[k[0]==='E'?from:to],q=a[k[1]==='E'?from:to];
    let x=p.entry,y=q.end;
    if(how!=='first') {
      x=sign===1?p.start_buy:p.start_sell;
      y=sign===1?q.finish_sell:q.finish_buy;
    }
    insist(p.events===q.events && p.funding_usdt===q.funding_usdt && x>0 && y>0,'reference pair');
    row[k]=+(sign>0?y>x:x>y);
    const fund=sign*q.carry_bp*q.entry/x;
    const net=sign*(y/x-1)*1e4-fund;
    row[k+'_net']=net-7-7*y/x;
    row[k+'_stress']=net-15-15*y/x;
  }
  row.entryEarly=row.LE-row.EE;
  row.entryLate=row.LL-row.EL;
  row.exitEarly=row.EL-row.EE;
  row.exitLate=row.LL-row.LE;
  row.entry=(row.entryEarly+row.entryLate)/2;
  row.exit=(row.exitEarly+row.exitLate)/2;
  row.modelE=row.BE-row.LE;
  row.modelL=row.BL-row.LL;
  insist(row.entry+row.exit+row.modelL===row.BL-row.EE,'total change');
  return row;
}

function intervals(g,report,from) {
  const calendar=[...new Set(g.map(a=>a.mm))].sort();
  insist(calendar.length===30 && g.length===603,'primary months');
  const byMonth=calendar.map(mm=>{
    const sub=g.filter(a=>a.mm===mm);
    return [sub.length,...fields.map(f=>sub.reduce((s,a)=>s+2*a[f],0))];
  });
  const dist=fields.map(()=>[]);
  let x=27122619n;
  const mask=(1n<<32n)-1n;
  for (let rep=0;rep<20000;rep++) {
    const v=new Int16Array(30);
    for(let draw=0;draw<30;draw++) {
      x^=(x<<13n)&mask;
      x^=x>>17n;
      x^=(x<<5n)&mask;
      v[Number(30n*x>>32n)]++;
    }
    const weighted=k=>byMonth.reduce((s,a,i)=>s+a[k]*v[i],0);
    const n=2*weighted(0);
    for (let j=0;j<4;j++) dist[j].push(weighted(j+1)/n);
  }
  const quant=(xs,p)=>{
    const pos=p*(xs.length-1), frac=pos%1;
    return xs[Math.floor(pos)]*(1-frac)+xs[Math.ceil(pos)]*frac;
  };
  fields.forEach((name,j)=>{
    const xs=dist[j].sort((a,b)=>a-b);
    match(report.find(r=>r.from===from && r.name===name),{
      to:from+60,observed:g.reduce((s,a)=>s+a[name],0)/g.length,
      low:quant(xs,.005),high:quant(xs,.995)});
  });
}

function verifyClock(data,files,base) {
  const tab=parse(files['crossed.csv']),pair=parse(files['contributions.csv']);
  const details=index(parse(files['matched.csv']),z=>[z.t,z.from,z.how]);
  const price=index(parse(base['receipt.csv']),z=>[z.window,z.lag,z.method,z.how]);
  const waits=index(parse(base['wait.csv']),z=>[z.window,z.from]);
  const ks=Object.keys(details).length;
  insist(tab.length===24 && pair.length===8 && ks===2948,'clock counts');
  const info=index(tab,z=>[z.window,z.from,z.how,z.original]);
  for(const window of ['primary','recent']) for (const from of [120,300]) for (const how of ['first','aggressor']) {
    const to=from+60;
    const cohort=data.filter(z=>z.window===window).map(z=>{
      const r=verifyOne(z,from,how);
      const audit={t:z.t,window,O:z.O,from,to,how};
      for (const k of [...keys,...fields]) audit[k]=r[k];
      match(details[[z.t,from,how]],audit);
      return {mm:z.mm,O:z.O,...r};
    });
    for(const d of [1,-1,0]) {
      const g=cohort.filter(z=>d===0 || d===z.O);
      const original=d>0?'long':d<0?'short':'all';
      const row=info[[window,from,how,original]];
      const total=k=>g.reduce((s,a)=>s+a[k],0);
      const spec={n:g.length,to};
      for(const k of [...keys,...fields,'entryEarly','entryLate','exitEarly','exitLate']) spec[k]=total(k);
      for(const k of keys) for(const p of ['net','stress']) spec[k+'_'+p]=total(k+'_'+p)/g.length;
      for(const clock of ['EE_LE','EL_LL','LE_BE','LL_BL']) {
        const [k,m]=clock.split('_');
        spec[clock+'_gain']=count(g,z=>!z[k] && z[m]);
        spec[clock+'_loss']=count(g,z=>z[k] && !z[m]);
      }
      match(row,spec);
      if(d===0) {
        for (const [k,lag,model] of [['EE',from,'O'],['LL',to,'O'],['BL',to,'B']])
          match(price[[window,lag,model,how]],{right:spec[k],net_bp:spec[k+'_net'],stress_bp:spec[k+'_stress']});
        if (how==='first') {
          match(waits[[window,from]],{wait:spec.entry+spec.exit,correction:spec.modelL,total:spec.BL-spec.EE});
          if(window==='primary') intervals(g,pair,from);
        }
      }
    }
  }
  return JSON.stringify({crossed_scenarios:ks,price_combinations:ks*6,summary:tab.length,
    paired:pair.length,draws:20000,linked_receipts:24,linked_waits:4},null,2)+'\n';
}
module.exports={verifyClock};
