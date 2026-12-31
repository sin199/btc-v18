import assert from 'node:assert/strict';
import {createHash} from 'node:crypto';
import {readFileSync} from 'node:fs';
import {fileURLToPath} from 'node:url';
import {loadDirection,direction} from './baseline/direction.mjs';
import {loadD6,predictD6} from './baseline/d6.mjs';
import {loadLocal,predictLocal} from './baseline/local.mjs';
import {contextFor,guardLocal} from './baseline/guard.mjs';
import {fresh,horizons,step,issueWindow} from './baseline/ledger.mjs';
import {joinMarket,score,decide,weightsSha256} from './d7.mjs';

export const venue='okx', symbol='BTC-USDT-SWAP';
export const scope='local prospective simulation only, no browser impression or trade';
export const baseCommit='7219611ba48dd5cf91d00081ed160eb95a519d47';
export const first=Date.parse('2026-12-31T17:00:00+08:00');
export const last=Date.parse('2027-01-01T15:00:00+08:00');
export const slots=Array.from({length:1+(last-first)/step},(_,i)=>first+i*step);
assert.equal(slots.length,265);
export const root=fileURLToPath(new URL('.',import.meta.url));
export const sha=b=>createHash('sha256').update(b).digest('hex');
const read=name=>readFileSync(root+name);
export const lock=sha(read('LOCK.sha256'));
for(const manifest of ['LOCK.sha256','baseline.sha256']) {
  for(const line of read(manifest).toString().trimEnd().split('\n')) {
    const [hash,path]=line.split('  ');
    assert(/^[\w.\/-]+$/.test(path) && !path.startsWith('/') && !path.includes('..'));
    assert.equal(sha(read(path)),hash,'Invalid locked file '+path);
  }
}
const pinned=async url=>{
  const name=fileURLToPath(url).split('/').at(-1);
  assert(['d1-okx.json','d6-okx.json','local-okx.json'].includes(name));
  return new Response(read('baseline/'+name));
};
const [m1,m6,mL]=await Promise.all([loadDirection(venue,pinned),loadD6(venue,pinned),loadLocal(venue,pinned)]);
const weights=read('d7-okx.json');
assert.equal(sha(weights),weightsSha256);
const m7=JSON.parse(weights);

export function urls(bar) {
  const url='https://www.okx.com/api/v5/';
  const options='&bar=5m&after='+bar+'&limit=';
  const trades=url+'market/trades?instId='+symbol+'&limit=';
  return {
    time:url+'public/time', candles:url+'market/candles?instId='+symbol+options+289,
    index:url+'market/index-candles?instId=BTC-USDT'+options+97,
    mark:url+'market/mark-price-candles?instId='+symbol+options+97,
    trade:trades+1,recent:trades+5
  };
}

export function original(snapshot,bar) {
  const {bars,asOf,receivedAt}=snapshot;
  assert.equal(snapshot.venue,venue);
  assert.equal(bars.length,289);
  assert.equal(bars.at(-1).t,bar);
  assert(bar<=asOf && asOf<=receivedAt && receivedAt<bar+issueWindow);
  return {
    d1:direction(venue,bars,asOf,m1),d6:predictD6(venue,bars,asOf,m6),
    local:predictLocal(venue,bars,asOf,mL),context:contextFor(bars)
  };
}

export function candidate(snapshot,source) {
  const path=urls(snapshot.bars.at(-1).t);
  const rows=key=>{
    const record=source.filter(s=>s.url===path[key]);
    assert.equal(record.length,1,'Auxiliary input missing');
    assert.equal(record[0].status,200);
    const a=JSON.parse(record[0].body);
    assert.equal(a.code,'0');
    return a.data;
  };
  const merged=joinMarket(snapshot.bars,rows('candles'),rows('index'),rows('mark'));
  return score(m7,merged,snapshot.asOf);
}

export function predict(part,d7,q) {
  const {d1,d6,local,context}=part;
  const g2=guardLocal({...d1,d6,local,context},q);
  return {d1,g2,context,g3:d7===null ? null:decide(d7,context,q)};
}

export function calls(prediction,q,issued) {
  const {d1,g2,context,g3}=prediction;
  assert(issued<d1.issue_before && fresh(q,venue,issued,d1.t));
  return horizons.map((minutes,i)=>({
    minutes,due:issued+minutes*60000,trend:Math.sign(context.hour),
    d1:d1.directions[i],g2:g2.shown[i],g2Reason:g2.reasons[i],
    d7:g3?.raw[i]??null,g3:g3?.shown[i]??null,g3Reason:g3?.reasons[i]??'unavailable'
  }));
}

export function assetKey(bar) {
  assert(slots.includes(bar));
  return 'okx-'+bar+'.json';
}
