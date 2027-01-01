import assert from 'node:assert/strict';
import {createTracker,compare} from './trend.mjs';
const ts=i=>(i+1)*300000;
const row=(i,c,volume=1)=>({venue:'bn',t:ts(i),high:c+0.1,low:c-0.1,close:c,volume});
const base=[1000,1000,1000,1000,1000,1000,999,998,997,996,995,994];
function run(prices,zero=-1,skip=-1){
  const next=createTracker('bn');
  return prices.map((p,i)=>i===skip?null:next(row(i,p,i===zero?0:1),ts(i)));
}
for(const sign of [1,-1]){
  const mirror=x=>1000+sign*(x-1000);
  const path=[...base,996,995,...Array(12).fill(995)].map(mirror);
  const a=run(path);
  assert.equal(a[12],null);
  assert.equal(a[13].side,-sign);
  assert.equal(a[13].pivot,mirror(996));
  assert.equal(a[13].trigger,mirror(995));
  assert.equal(a[24],a[13]);
  assert.equal(a[25],null);
  assert.deepEqual(compare(sign,a[14]),{g2:sign,t9:-sign,w:0});
  assert.deepEqual(compare(0,a[14]),{g2:0,t9:0,w:0});
  for(let k=1;k<=path.length;k++)assert.deepEqual(run(path.slice(0,k)),a.slice(0,k));
  path[15]=mirror(996);
  assert.equal(run(path)[15],null);
  assert.equal(run(path,14)[14],null);
  assert.equal(run(path,-1,13)[14],null);
}
assert.equal(run([...base,996,1000,994]).at(-1),null);
assert.equal(run([...base,996,996,996,996,995]).at(-1),null);
assert.equal(run([...base,995,995,995,996,995]).at(-1),null);
const next=createTracker('bn');
assert.throws(()=>next(row(0,50),ts(0)-1));
assert.throws(()=>next({...row(0,50),venue:'okx'},ts(0)));
assert.throws(()=>next(row(0,NaN),ts(0)));
next(row(0,50),ts(0));
assert.throws(()=>next(row(0,50),ts(0)));
assert.throws(()=>compare(2,null));
console.log('T9 symmetry, threshold equality, expiry, rebound, zeros, gaps and time guard passed');
