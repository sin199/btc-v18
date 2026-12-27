'use strict';
const {simple,check,group,total,month}=require('../response/base.cjs');
const {generate,percentile}=require('../response/paired.cjs');

const basic=[...simple,'follow','fade','R'];
const compared=['O','A','Q','N','simple'];

function pairs(main) {
  const groups=[...group(main,a=>month(a.t)).values()];
  check(groups.length===30 && main.length===603,'calendar');
  const out=[];
  for (const lag of [180,360]) {
    const names=['B',...compared.slice(0,4),...basic];
    const counts=g=>names.map(m=>total(g,a=>a[m]*(a[lag].end-a[lag].entry)>0));
    const full=counts(main);
    const byMonth=groups.map(counts);
    const draw=generate(27122619);
    const dist=compared.map(()=>[]);
    for(let k=0;k<20000;k++){
      let n=0;
      const sums=new Int32Array(names.length);
      for (let i=0;i<30;i++) {
        const j=draw(30);
        n+=groups[j].length;
        for (let m=0;m<names.length;m++) sums[m]+=byMonth[j][m];
      }
      for (let i=0;i<5;i++){
        const other=i===4?Math.max(...sums.subarray(5)):sums[1+i];
        dist[i].push((sums[0]-other)/n);
      }
    }
    for(let i=0;i<5;i++) {
      const sorted=dist[i].sort((a,b)=>a-b);
      const j=i===4?full.indexOf(Math.max(...full.slice(5)),5):1+i;
      out.push({lag,against:compared[i],best:names[j],n:main.length,
        right:full[0],reference:full[j],difference:(full[0]-full[j])/main.length,
        low:percentile(sorted,0.005),high:percentile(sorted,0.995),
        trials:20000,level:0.99});
    }
  }
  return out;
}

function decide(summary,paired) {
  const scope=summary.filter(a=>a.window==='primary' && a.model==='B' &&
    ['all','long','short'].includes(a.group));
  check(scope.length===6 && paired.length===10,'decision scope');
  const checks={
    count:scope.every(x=>x.n>=(x.group==='all'?600:100)),
    direction:scope.every(x=>10*x.right>=7*x.n),
    fast:paired.filter(x=>x.lag===180).every(x=>x.low>0),
    slow:paired.filter(x=>x.lag===360).every(x=>x.difference>0)
  };
  return JSON.stringify({...checks,pass:Object.values(checks).every(Boolean)},null,2)+'\n';
}

module.exports={basic,pairs,decide};
