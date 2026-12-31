// Offline error attribution. Closed prices are proxies only, never inserted in live ledgers.
import assert from 'node:assert/strict';
import {readFileSync,writeFileSync} from 'node:fs';
import {gunzipSync} from 'node:zlib';
import {createHash} from 'node:crypto';
import {direction,loadDirection} from '../live/direction.mjs';
import {predictD6,loadD6} from '../live/d6.mjs';
import {predictLocal,loadLocal} from '../live/local.mjs';
import {contextFor,guardLocal} from '../live/guard.mjs';
import {latest} from '../live/model.mjs';

const step=300000,end=1798720200000, incident=Date.parse('2026-12-31T16:35:00+08:00');
const stamp=t=>new Date(t+8*3600000).toISOString().slice(0,16);
const file=name=>new URL(name,import.meta.url);
const read=name=>readFileSync(file(name));
const json=name=>JSON.parse(read(name));
const digest=b=>createHash('sha256').update(b).digest('hex');
const checksums={
  okx:['dced3d551a0a429f909b7d515ad8f33632b668c13e25a7b7c969df2375a77153','9657e1db1cc6db2b163f532b467e8d4f65afe5b553689603d2681673dc358f2f'],
  bn:['9e161423fb6086d5b7a168ba59c79db4dbdc9ee1885de5c49e94fa82ed69bb19','e94e43207971d9e8ab25c8970eba767ff9ce38a06e8fe01f3a5e70aaf39402a4']
};
function bars(venue,older) {
  const ok=venue==='okx';
  const raw=read(older?'../../joint-target/inputs/'+venue+'.csv.gz':venue+'.json');
  assert.equal(digest(raw),checksums[venue][Number(older)]);
  if (older) return gunzipSync(raw).toString().trim().split('\n').slice(1).map(line=>{
    const [t,open,high,low,close,volume]=line.split(',').map(Number);
    return {venue,t,open,high,low,close,volume};
  });
  const rows=JSON.parse(raw);
  assert.equal(rows.length,1200);
  return rows.map((r,i)=>{
    const t=Number(r[0])+step, [open,high,low,close]=r.slice(1,5).map(Number);
    const volume=Number(r[ok?6:5]), vwap=Number(r[7])/volume;
    assert.equal(t,end-(1199-i)*step);
    assert.ok(ok?r[8]==='1':r[6]===t-1);
    assert.ok(low-.01<=vwap && vwap<=high+.01);
    return {venue,t,open,high,low,close,volume};
  });
}
const rounded=x=>Number(x.toFixed(5));
const votes=[],summary=[],checks=[];
const receipts=json('receipts.json');
const loaders={'d1':'forward/weights','d6':'d6/weights',local:'d6/local_weights'};
for (const venue of ['okx','bn']) {
  const readWeight=async url=>{
    const key=url.pathname.split('/').at(-1).split('-')[0];
    return new Response(read('../../'+loaders[key]+'/'+venue+'.json'));
  };
  const [old,broad,local]=await Promise.all([loadDirection,loadD6,loadLocal].map(f=>f(venue,readWeight)));
  for (const older of [false,true]) {
    const data=bars(venue,older), rows=[];
    assert.equal(data.length,older?3456:1200);
    const start=older?288:data.length-289;
    for (let i=start;i<data.length-(older?12:6);i++) {
      const {t,close}=data[i], window=data.slice(i-288,i+1);
      const p=direction(venue,window,t,old);
      p.d6=predictD6(venue,window,t,broad);
      p.local=predictLocal(venue,window,t,local);
      p.context=contextFor(window);
      const guard=guardLocal(p,{venue,t,price:close});
      if (!older && venue==='okx' && [incident,incident+2*step].includes(t)) {
        const receipt=receipts[Number(t!==incident)];
        const live=guardLocal(p,{venue,t:receipt.origin.t,price:Number(receipt.origin.px)});
        assert.deepEqual(live.shown,[1,1,1]);
        assert.equal(Math.floor(Number(receipt.origin.px)*(1-live.limitBp/10000)*10+1e-7)/10,Number(receipt.sl));
        const entry=latest(venue,data.slice(0,i+1),t,json('../frozen/okx.json'));
        checks.push({time:stamp(t),d1:p.directions,l1:p.local.scores,d6:p.d6.scores,cuts:p.d6.cuts,
          shown:live.shown,context:p.context,conditional:entry.side,reason:entry.reason});
      }
      for (const [j,h] of p.horizons.entries()) {
        if (i+h/5>=data.length) continue;
        const finish=data[i+h/5].close, actual=Math.sign(finish-close);
        const g2=guard.shown[j], d1=p.directions[j], d6=p.d6.scores[j], cut=p.d6.cuts[j];
        const weak=Boolean(g2 && d1!==g2 && Math.sign(d6)===g2 && Math.abs(d6)<cut);
        const prior=Math.sign(p.context.hour);
        const line={venue,beijing:stamp(t),t,h,close,finish,actual,g2,d1,l1:rounded(p.local.scores[j]),
          d6:rounded(d6),cut:rounded(cut),weakOnly:+weak,hourBp:rounded(p.context.hour),
          counter:+(prior*g2<0),unanimous:+(g2!==0 && guard.shown.every(x=>x===g2)),
          correct:g2?+(g2===actual):'',net14bp:g2?rounded((finish/close-1)*g2*1e4-14):''};
        rows.push(line);
        if (!older) votes.push(line);
      }
    }
    for (const sample of older?['dec18-28']:['24h','since1635']) for (const h of [30,45,60]) {
      const eligible=rows.filter(r=>r.h===h && (sample!=='since1635' || r.t>=incident));
      const sent=eligible.filter(r=>r.g2),n=sent.length;
      const hits=xs=>xs.filter(r=>r.correct).length;
      let next=0;
      const spaced=sent.filter(r=>{ if(r.t<next)return false;next=r.t+h*60000;return true; });
      const row={venue,sample,h,slots:eligible.length,issued:n,hits:hits(sent),coverage:rounded(n/eligible.length),
        meanNet14bp:rounded(sent.reduce((a,r)=>a+r.net14bp,0)/n),
        d1Hits:sent.filter(r=>r.d1===r.actual).length,
        momentumHits:sent.filter(r=>r.actual*Math.sign(r.hourBp)>0).length,
        spaced:spaced.length,spacedHits:hits(spaced)};
      for (const [name,filter] of Object.entries({long:r=>r.g2===1,short:r=>r.g2===-1,counter:r=>r.counter,
        unanimous:r=>r.unanimous,weakOnly:r=>r.weakOnly})) {
        const group=sent.filter(filter);
        row[name]=group.length;
        row[name+'Hits']=hits(group);
      }
      row.weakD1Hits=sent.filter(r=>r.weakOnly && r.d1===r.actual).length;
      row.switchHits=row.hits-row.weakOnlyHits+row.weakD1Hits;
      summary.push(row);
    }
  }
}
assert.equal(checks.length,2);
const csv=rows=>[Object.keys(rows[0]).join(','),...rows.map(r=>Object.values(r).join(','))].join('\n')+'\n';
for (const [name,value] of Object.entries({'votes.csv':csv(votes),'summary.csv':csv(summary),
  'attribution.json':JSON.stringify(checks,null,2)+'\n'})) {
  if (process.argv.includes('--write')) writeFileSync(file(name),value,{flag:'wx'});
  else assert.equal(value,read(name).toString());
}
console.log('Verified',votes.length,'recent decisions including watches,',summary.length,'summary rows,',checks.length,'timestamped groups');
