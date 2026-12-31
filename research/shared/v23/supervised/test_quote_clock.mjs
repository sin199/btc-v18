// Reproduce the real request/expiry boundary on both releases without network.
// Re-sync for the new release is a controlled fixture, not a historical response.
import assert from 'node:assert/strict';
import {execFileSync} from 'node:child_process';
import {createHash} from 'node:crypto';
import * as current from './live/market.mjs';
const source='7219611ba48dd5cf91d00081ed160eb95a519d47:research/shared/v23/supervised/live/market.mjs';
const bytes=execFileSync('git',['show',source]);
assert.equal(createHash('sha256').update(bytes).digest('hex'),'9daa226aa20b808a1762effedf89a077aca6194847e979fdddafe9bf03c7161a');
const old=await import('data:text/javascript;base64,'+bytes.toString('base64'));
const physical=Date.now;
const timer=Object.getOwnPropertyDescriptor(globalThis,'performance');
let now;
Date.now=()=>now;
Object.defineProperty(globalThis,'performance',{configurable:true,value:{now:()=>now-1798706709000}});
try {
  for(const lib of [old,current]) {
    now=1798706709079;
    const sequence=[];
    const fetcher=async value=>{
      const url=new URL(value);
      assert.equal(url.hostname,'www.okx.com');
      const send=data=>Response.json({code:'0',data:[data]});
      if(url.pathname.endsWith('/time')) {
        sequence.push('clock');
        if(sequence.length===1) {
          now=1798706709460;
          return send({ts:'1798706709316'});
        }
        // Fixture only. Use a successful time sync with zero extra latency.
        return send({ts:String(now)});
      }
      assert.equal(url.pathname,'/api/v5/market/trades');
      assert.equal(url.searchParams.get('instId'),'BTC-USDT-SWAP');
      sequence.push('raw');
      const first=sequence.length===2;
      now=first?1798706709785:1798706799655;
      return send({instId:'BTC-USDT-SWAP',sz:'1',
        tradeId:first?'3375136606':'3375140650',ts:first?'1798706707911':'1798706798468',
        px:first?'51050.1':'51075.4'});
    };
    const a=await lib.quote('okx',fetcher);
    assert.equal(a.trade_id,3375136606);
    now=1798706799430;
    assert.equal(now-a.clock.deviceClockReceivedAt,89970);
    if(lib===old) {
      await assert.rejects(lib.quote('okx',fetcher),/正在重新校时/);
      assert.deepEqual(sequence,['clock','raw','raw']);
    } else {
      const b=await lib.quote('okx',fetcher);
      assert.equal(b.trade_id,3375140650);
      assert.equal(b.price,51075.4);
      assert.equal(b.receivedAt-b.t,1187);
      assert.deepEqual(sequence,['clock','raw','clock','raw']);
    }
  }
  console.log('PASS controlled replay of 89,970 to 90,195 ms expiry: v7 rejects, current renews before raw request');
} finally {
  Date.now=physical;
  Object.defineProperty(globalThis,'performance',timer);
}
