import assert from 'node:assert/strict';
import {createStorage} from './live/storage.mjs';
import {createLedger, horizons} from './live/ledger.mjs';

const prefix = 'v23-forward-v1/';
const issueKey = prefix+'issue/okx/100';
const endKey = prefix+'end/okx/100/30';
const planKey = prefix+'plan/okx/100';
const stopKey = prefix+'withdraw/okx/100/30';
function mock() {
  const data = new Map();
  return {
    data, fault:()=>'', reads:0, scans:0,
    get length() { return data.size; },
    getItem(k) { this.reads++; return data.get(k) ?? null; },
    key(i) { this.scans++; return [...data.keys()][i] ?? null; },
    removeItem:k => data.delete(k),
    setItem(k,v) {
      const mode = this.fault(k,v);
      if (mode === 'reject') throw Error('quota');
      if (mode === 'drop') return;
      data.set(k,String(v));
      if (mode === 'late-error') throw Error('acknowledgement');
    },
  };
}
const enumerate = s => Array.from({length:s.length},(_,i)=>s.key(i)).sort();

{
  const local = mock(), notes = [];
  local.setItem('unrelated','same origin');
  local.setItem(issueKey,'original');
  const storage = createStorage(local,null,s=>notes.push(s));
  assert.deepEqual(enumerate(storage),[issueKey]);
  assert.equal(storage.key(1),null);
  assert.equal(storage.getItem('unrelated'),null);
  assert.throws(()=>storage.setItem('unrelated','changed'),/范围/);
  assert.throws(()=>storage.setItem(issueKey,'changed'),/覆盖/);
  storage.setItem(issueKey,'original');
  local.reads = 0;
  assert.equal(storage.getItem(issueKey),'original');
  assert.equal(local.reads,1);
  const padding = [...local.data.keys()].find(k=>k.startsWith(prefix+'~'));
  assert.ok(padding);
  // Free padding and retry. A successful retry or a thrown acknowledgement is not degradation.
  local.fault = k => k === endKey && local.data.has(padding) ? 'reject' : '';
  storage.setItem(endKey,'settled');
  assert.equal(local.getItem(endKey),'settled');
  assert.ok(!local.data.has(padding));
  local.fault = ()=>'late-error';
  storage.setItem(stopKey,'withdrawn');
  assert.equal(local.getItem(stopKey),'withdrawn');
  assert.deepEqual(notes,[]);
  assert.deepEqual(storage.status().degraded,[]);
  assert.equal(local.getItem('unrelated'),'same origin');
}

{
  // Another open tab and a fresh wrapper after reload both see the original stop.
  const local = mock(), notes = [];
  const tab1 = createStorage(local,mock(),s=>notes.push(s));
  const tab2 = createStorage(local,mock());
  const ledger = createLedger(tab1);
  const t = 1798528200000, venue = 'okx';
  const pred = {venue,t,version:'V23-D1',horizons,directions:[1,-1,1],agreement:[true,true,true],
    guard:{version:'V23-G2',limitBp:15,shown:[1,-1,0],reasons:['agree','agree','split'],
      d6:{version:'V23-D6',venue,t,scores:[.3,-.1,.4],cuts:[.1,.1,.1]},
      local:{version:'V23-L1',venue,t,scores:[.3,-.1,0]}}};
  const quote = {venue,t:t+5800,receivedAt:t+5900,price:50000,trade_id:12};
  const group = ledger.issue(pred,quote,t+6000);
  assert.equal(tab2.length,1);
  local.fault = k=>k.includes('/withdraw/') ? 'reject' : '';
  const stop = ledger.withdrawCall(group,group.calls[0],t+8000,'逆向触线',
    {venue,t:t+7100,receivedAt:t+7200,price:49900,trade_id:13});
  assert.equal(tab2.length,2,'appending despite release of padding must update the other page');
  assert.deepEqual(createLedger(tab2).callWithdrawal(group,group.calls[0]),stop);
  const outage = ledger.withdraw(group,t+10000,'行情失联');
  const reload = createStorage(local,mock());
  const db = createLedger(reload);
  const original = db.find(venue,t);
  assert.deepEqual(db.issues(venue),[group]);
  assert.deepEqual(db.callWithdrawal(original,original.calls[0]),stop);
  assert.deepEqual(db.withdrawal(original),outage);
  assert.deepEqual(db.withdraw(original,t+20000,'第二次撤回'),outage);
  assert.equal(notes.length,2);
  assert.ok(notes.every(s=>s.includes('本机保存失败')));
  assert.deepEqual(reload.status().degraded,[
    {key:prefix+'withdraw/'+group.id+'/30',location:'local-backup'},
    {key:prefix+'withdraw/'+group.id,location:'local-backup'},
  ]);
  local.fault = ()=>'';
  assert.throws(()=>reload.setItem(prefix+'withdraw/'+group.id,'new value'),/覆盖/);
  assert.equal(local.getItem(prefix+'withdraw/'+group.id),null);
}

{
  const local = mock(), tab = mock(), notes = [];
  const storage = createStorage(local,tab,s=>notes.push(s));
  storage.setItem(issueKey,'original');
  storage.setItem(planKey,'pending');
  local.fault = k=>k === planKey ? 'drop' : '';
  storage.setItem(planKey,'opened');
  assert.equal(storage.getItem(planKey),'opened');
  assert.equal(local.getItem(planKey),'pending');
  local.fault = ()=>'reject';
  storage.setItem(stopKey,'stopped');
  assert.equal(createStorage(local,tab).getItem(stopKey),'stopped');
  tab.fault = ()=>'drop';
  storage.setItem(endKey,'page only');
  assert.equal(createStorage(local,tab).getItem(endKey),'page only');
  assert.throws(()=>storage.setItem(stopKey,'override'),/覆盖/);
  assert.throws(()=>storage.setItem(endKey,'override'),/覆盖/);
  assert.equal(storage.getItem(stopKey),'stopped');
  assert.equal(storage.getItem(endKey),'page only');
  assert.deepEqual(storage.status(),{degraded:[
    {key:planKey,location:'local-backup'},{key:stopKey,location:'session'},
    {key:endKey,location:'memory'},
  ],localAvailable:true,sessionAvailable:true});
  assert.equal(notes.length,3);
  assert.match(notes[1],/标签页/);
  assert.match(notes[2],/刷新前/);
  local.scans = 0;
  assert.deepEqual(enumerate(storage),[issueKey,endKey,planKey,stopKey].sort());
  assert.equal(local.scans,0,'enumerating a cached view must not scan every layer for every key');
  local.reads = 0;
  for (let i=0; i<4; i++) assert.ok(storage.key(i));
  assert.equal(local.reads,0,'key(i) should not probe local storage');
  local.fault = k=>k.includes('/withdraw/') ? 'reject' : '';
  storage.setItem(prefix+'withdraw/okx/200','another stop');
  assert.equal(notes.length,3,'a less severe fallback must not replace the memory warning');
  assert.equal(local.getItem(issueKey),'original');
  assert.equal(tab.getItem(stopKey),'stopped');
  assert.equal(local.getItem(endKey),null);
  assert.equal(tab.getItem(endKey),null);
}

{
  const local = mock();
  local.setItem(prefix+'~b/%ZZ','bad escape');
  local.setItem(issueKey,'original');
  const storage = createStorage(local,null);
  assert.deepEqual(enumerate(storage),[issueKey]);
  // Simulate an external replacement with identical length and request a fresh view.
  local.removeItem(issueKey);
  local.setItem(endKey,'external');
  storage.invalidate();
  assert.deepEqual(enumerate(storage),[endKey]);
}

{
  const inaccessible = {get length(){ throw Error('denied'); }};
  assert.throws(()=>createStorage(null,mock()),/原始账本/);
  assert.throws(()=>createStorage(inaccessible,mock()),/denied/);
  assert.equal(createStorage(mock(),inaccessible).status().sessionAvailable,false);
  const local = mock(), storage = createStorage(local,mock());
  local.getItem = ()=>{ throw Error('lost access'); };
  assert.throws(()=>storage.getItem(issueKey),/lost access/);
  assert.throws(()=>storage.setItem(issueKey,'new'),/lost access/);
}

console.log('PASS storage reserve, verified writes, reload, cross-tab stop, scoped union, immutable fallback and failed reads');
