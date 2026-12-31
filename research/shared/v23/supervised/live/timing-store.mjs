// Supplementary measurements never consume the primary ledger's localStorage quota.
// IndexedDB is optional. On failure retain this tab's observations for export.
import {pointKey,readPoint} from './timing.mjs?v=timing1';

const dbName='v23-timing-v1', table='proofs';
const equalPrice=(a,b)=>['venue','t','price','trade_id','previous_trade_id','previous_t']
  .every(k=>a?.trade?.[k]===b?.trade?.[k]);

export function createTimingStore({factory=()=>globalThis.indexedDB,onChange=()=>{},
  broadcast=()=>typeof BroadcastChannel==='function'?new BroadcastChannel(dbName):null}={}) {
  const cache=new Map(), verified=new Set(), rejected=new Set();
  let db, channel, state='opening', closed=false, pending=0;
  function status() { return {state,invalid:rejected.size,pending}; }
  function fail() {
    if(closed) return;
    if(db) db.close();
    db=null;
    channel?.close();
    channel=null;
    state='memory';
    onChange();
  }
  function reject(key) {
    if(rejected.has(key)) return;
    rejected.add(key);
    verified.delete(key);
    onChange();
  }
  function loaded(value) {
    if(!value || typeof value.key!=='string') return;
    const prior=cache.get(value.key);
    if(prior && !equalPrice(prior,value)) {
      reject(value.key);
      return;
    }
    cache.set(value.key,value);
    verified.delete(value.key);
  }
  function notify(key) {
    if(!db || typeof key!=='string' || key.length>180 || cache.has(key)) return;
    try {
      const read=db.transaction(table).objectStore(table).get(key);
      read.onsuccess=()=>{ if(read.result) { loaded(read.result); onChange(); } };
      read.onerror=fail;
    } catch { fail(); }
  }

  const ready=new Promise(resolve=>{
    let finished=false, timer;
    function finish(ok) {
      if(finished) return;
      finished=true;
      clearTimeout(timer);
      if(!ok) fail();
      else {
        state='indexedDB';
        try {
          channel=broadcast();
          if(channel) channel.onmessage=e=>notify(e.data);
        } catch { channel=null; }
        onChange();
      }
      resolve(status());
    }
    try {
      const factoryValue=factory();
      if(!factoryValue) return finish(false);
      const opening=factoryValue.open(dbName,1);
      timer=setTimeout(()=>finish(false),3000);
      opening.onupgradeneeded=()=>{
        if(!opening.result.objectStoreNames.contains(table)) opening.result.createObjectStore(table,{keyPath:'key'});
      };
      opening.onerror=opening.onblocked=()=>finish(false);
      opening.onsuccess=()=>{
        if(finished || closed) {opening.result.close();finish(false);return;}
        try {
          db=opening.result;
          db.onversionchange=fail;
          db.onclose=fail;
          const query=db.transaction(table).objectStore(table).getAll();
          query.onerror=()=>finish(false);
          query.onsuccess=()=>{
            if(finished) return;
            for(const p of query.result) loaded(p);
            finish(true);
          };
        } catch { finish(false); }
      };
    } catch { finish(false); }
  });

  function get(issue,offset) {
    const key=pointKey(issue,offset);
    if(rejected.has(key) || !cache.has(key)) return null;
    const p=cache.get(key);
    if(verified.has(key)) return p;
    try {
      const checked=readPoint(issue,offset,p);
      verified.add(key);
      cache.set(key,checked);
      return checked;
    } catch {
      reject(key);
      return null;
    }
  }
  function add(issue,p) {
    if(state==='opening' || closed) return false;
    const checked=readPoint(issue,p.offset,p);
    const {key}=checked;
    if(rejected.has(key)) return false;
    if(cache.has(key)) {
      const old=get(issue,p.offset);
      if(!equalPrice(old,p)) reject(key);
      return false;
    }
    cache.set(key,checked);
    verified.add(key);
    if(db) {
      try {
        // A single read-write transaction serializes competing foreground tabs.
        const tx=db.transaction(table,'readwrite'), store=tx.objectStore(table);
        const first=store.get(key);
        pending++;
        first.onsuccess=()=>{
          if(first.result) loaded(first.result);
          else store.add(checked);
        };
        tx.oncomplete=()=>{
          pending--;
          try { channel?.postMessage(key); } catch { /* Reload still reads disk. */ }
          onChange();
        };
        tx.onabort=()=>{pending--;fail();};
      } catch { fail(); }
    }
    onChange();
    return true;
  }
  function close() {
    closed=true;
    db?.close();
    channel?.close();
  }
  return {status,ready,get,add,close,has:(issue,offset)=>cache.has(pointKey(issue,offset))};
}
