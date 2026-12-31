import assert from 'node:assert/strict';
import {prove,offsets} from './settle.mjs';
const t=1798707602000;
const q={trade_id:88,t:t-50,price:100};
const row=(id,ts,px=101)=>({instId:'BTC-USDT-SWAP',sz:'1',tradeId:String(id),px:String(px),ts:String(ts)});
const valid=()=>[[row(88,q.t,100)],[row(89,t),row(88,q.t,100)],[row(88,q.t,100),row(89,t)]];
const verify=pages=>{
  let i=0;
  const paths=['2&after='+t+'&limit=1','1&after=90&limit=2','1&before=87&after=90&limit=2'];
  return prove(t,q,url=>{
    assert.equal(url,'https://www.okx.com/api/v5/market/history-trades?instId=BTC-USDT-SWAP&type='+paths[i]);
    return pages[i++];
  });
};
assert.deepEqual(await verify(valid()),{previous:{id:88,t:q.t,price:100},next:{id:89,t,price:101}});
for(const offset of [1,14999,15000,15001,-1]) {
  const data=valid();
  data[1][0]=data[2][1]=row(89,t+offset);
  if(offset>15000 || offset<0) await assert.rejects(verify(data));
  else assert.equal((await verify(data)).next.t,t+offset);
}
for(const mutate of [p=>p[0][0].ts=String(t),p=>p[2][1].tradeId='90',p=>p[2][1].px='99',
  p=>p[2][1].instId='BTC-USDT',p=>p[1].pop(),p=>p[0].pop(),p=>p[1][1].sz='-1',
  p=>p[1][0].tradeId='90',p=>p[1][1].px='200',p=>p[1][1].ts='0']) {
  const p=valid();
  mutate(p);
  await assert.rejects(verify(p));
}
assert.equal(new Set(offsets).size,18);
for(const delay of [0,2,5]) for(const h of [0,30,45,60]) assert(offsets.includes(delay+h));
for(let i=0;i<=65;i+=5) assert(offsets.includes(i));
console.log('PASS exact and inclusive 15s boundaries, gaps, identity, price, duplicate and adjacent checks');
