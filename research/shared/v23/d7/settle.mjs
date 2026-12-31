// Read-only results collector. Deliberately has no model, issue writer or candle API.
import assert from 'node:assert/strict';
import {createHash} from 'node:crypto';
import {existsSync,mkdirSync,readFileSync,readdirSync,writeFileSync} from 'node:fs';
import {join,resolve} from 'node:path';
import {fileURLToPath} from 'node:url';
import {setTimeout as wait} from 'node:timers/promises';

const first=Date.parse('2026-12-31T17:00:00+08:00');
const last=Date.parse('2027-01-01T15:00:00+08:00');
const deadline=Date.parse('2027-01-01T08:20:00Z');
const maxWait=15000, cut=90000, step=300000;
const lock='07bc45670463e838fb4261a1abb51a82830ded23d84f1455dba0f79e6a0ea760';
const history='https://www.okx.com/api/v5/market/history-trades?instId=BTC-USDT-SWAP&type=';
const funding='https://www.okx.com/api/v5/public/funding-rate-history?instId=BTC-USDT-SWAP&limit=10';
const symbol='BTC-USDT-SWAP';
export const offsets=[0,2,5,10,15,20,25,30,32,35,40,45,47,50,55,60,62,65];
const minute=60000;
const hash=b=>createHash('sha256').update(b).digest('hex');
const now=Date.now;
const epoch=t=>Number.isSafeInteger(t) && t>0;
const number=x=>typeof x==='string' && /^\d+(\.\d+)?$/.test(x) && Number.isFinite(+x) && +x>0;
function record(path,obj) {
  writeFileSync(path,JSON.stringify(obj)+'\n',{flag:'wx',mode:0o600,flush:true});
}

export function checkIssue(receipt,bytes) {
  assert(receipt.valid===true && receipt.hash===hash(bytes) && receipt.lock===lock);
  const issue=JSON.parse(bytes);
  const {bar,issued,deviceIssued,quote:q}=issue;
  assert(receipt.bar===bar && receipt.issued===issued && issue.lock===lock &&
    epoch(bar) && bar>=first && bar<=last && bar%step===0 && issue.slot===1+(bar-first)/step);
  assert(issue.status==='issued' && issue.venue==='okx' && issue.symbol===symbol &&
    epoch(issued) && issued>=bar && issued<bar+cut && epoch(deviceIssued) &&
    deviceIssued>=bar && deviceIssued<=receipt.saved && receipt.saved<bar+cut &&
    epoch(receipt.savedExchange) && issued<=receipt.savedExchange && receipt.savedExchange<bar+cut);
  assert(q.venue==='okx' && epoch(q.t) && q.t>=bar && q.t<=q.receivedAt && q.receivedAt<=issued &&
         issued-q.t<=5000 && epoch(q.trade_id) && Number.isFinite(q.price) && q.price>0);
  assert(issue.calls.length===3 && issue.calls.every((x,i)=>x.minutes===[30,45,60][i] &&
         x.due===issued+x.minutes*minute));
  return {bar,issued,quote:q,hash:receipt.hash};
}

function trade(row) {
  assert(row.instId===symbol && number(row.px) && number(row.sz) && number(row.ts) &&
    number(row.tradeId) && epoch(+row.ts) && epoch(+row.tradeId));
  return {id:+row.tradeId,t:+row.ts,price:+row.px};
}

export async function prove(due,q,read) {
  assert(epoch(due) && q.t<=due);
  const prior=await read(history+'2&after='+due+'&limit=1');
  assert.equal(prior.length,1,'missing prior');
  const p=trade(prior[0]);
  assert(p.t<due && epoch(p.id+2) && p.id>1,'bad preceding trade');
  const id=p.id+2;
  const ordered=rows=>rows.map(trade).sort((a,b)=>a.id-b.id);
  const rows=ordered(await read(history+'1&after='+id+'&limit=2'));
  assert.equal(rows.length,2,'missing adjacent trade');
  const [previous,next]=rows;
  assert.deepEqual(previous,p);
  assert(next.id===p.id+1 && next.t>=due && next.t<=due+maxWait &&
    (next.id>q.trade_id || (next.id===q.trade_id && next.t===q.t && next.price===q.price)),
    'no eligible adjacent pair within 15s');
  const cross=await read(history+'1&before='+(p.id-1)+'&after='+id+'&limit=2');
  assert.deepEqual(ordered(cross),rows,'cross check by bounded trade IDs failed');
  return {previous,next};
}

function readReceipts(folder,seen) {
  const path=join(folder,'receipts');
  if(!existsSync(path)) return;
  for(const name of readdirSync(path).sort()) {
    if(seen.has(name)) continue;
    assert(/^okx-\d{13}\.json$/.test(name));
    const r=JSON.parse(readFileSync(join(path,name)));
    assert.equal(name,'okx-'+r.bar+'.json');
    assert.equal(r.file,'issues/'+name);
    if(!r.valid) {seen.set(name,null);continue}
    seen.set(name,checkIssue(r,readFileSync(join(folder,r.file))));
  }
}
function key(bar,offset) {
  return bar+'-'+String(offset).padStart(2,'0');
}

async function run(folder,mode) {
  assert.equal(hash(readFileSync(join(folder,'LOCK.sha256'))),lock);
  process.umask(0o077);
  const pairs=join(folder,'pairs'), errors=join(folder,'pair-errors');
  for(const d of [pairs,errors]) mkdirSync(d,{recursive:true});
  const stop=join(folder,'settlement-stop.json');
  const issued=new Map(),attempts=new Map();
  const delays=[0,30000,180000,1200000,3600000];
  let earliest=0;
  const pending=new Map();
  // Each result is bound to a prior, durable receipt. Failed lookups have their own files.
  const completed=new Set(readdirSync(pairs));
  function plan() {
    readReceipts(folder,issued);
    for(const item of issued.values()) {
      if(!item) continue;
      for(const offset of offsets) {
        const id=key(item.bar,offset);
        const name=id+'.json';
        if(completed.has(name)||pending.has(id)) continue;
        let n=0, t=0;
        for(;n<delays.length;n++) {
          const path=join(errors,id+'-'+(n+1)+'.json');
          if(!existsSync(path)) break;
          t=JSON.parse(readFileSync(path)).failed;
        }
        const due=item.issued+offset*minute;
        pending.set(id,{id,name,item,offset,due});
        attempts.set(id,{n,after:n===delays.length?Infinity:Math.max(due+19000,t+delays[n])});
      }
    }
  }
  async function read(url,pages) {
    assert(url.startsWith(history)||url===funding);
    if(now()<earliest) await wait(earliest-now());
    assert(!existsSync(stop) && now()<deadline-6500,'halted or deadline reached');
    const page={url,requested:now()};
    pages.push(page);
    earliest=page.requested+550;
    const r=await fetch(url,{signal:AbortSignal.timeout(6000),cache:'no-store',
      credentials:'omit',redirect:'error',referrerPolicy:'no-referrer'});
    page.status=r.status;
    if([401,403,418,451].includes(r.status)) {
      record(stop,{url,status:r.status,at:now()});
      throw Error('Access denied');
    }
    if(r.status===429) {
      const h=r.headers.get('retry-after');
      const until=Number.isFinite(+h)?now()+Number(h)*1000:Date.parse(h);
      earliest=Math.max(now()+60000,Number.isFinite(until)?until:0);
    }
    assert(r.status===200 && !r.redirected,'HTTP '+r.status);
    const body=await r.text();
    page.received=now();
    assert(body.length<25000);
    page.sha256=hash(body);
    page.body=body;
    const parsed=JSON.parse(body);
    if(parsed.code==='50011') earliest=now()+60000;
    assert(parsed.code==='0' && Array.isArray(parsed.data),'OKX '+parsed.code);
    return parsed.data;
  }
  async function resolveOne(target) {
    const {item,offset,due,id,name}=target, {bar,issued,quote:q}=item;
    const row={bar,issued,issueSha256:item.hash,due,offset,pages:[]};
    let result;
    try {
      result=await prove(due,q,url=>read(url,row.pages));
      assert(result.next.t<=row.pages[0].requested && row.pages.at(-1).received<=deadline);
    } catch(error) {
      const a=attempts.get(id);
      a.n++;
      const failed=now();
      a.after=a.n===delays.length?Infinity:failed+delays[a.n];
      record(join(errors,id+'-'+a.n+'.json'),{...row,attempt:a.n,failed,error:error.message});
      console.log('lookup error',id,a.n,error.message.slice(0,120));
      return;
    }
    record(join(pairs,name),{...row,...result});
    pending.delete(id);
    completed.add(name);
  }
  const fundingPath=join(folder,'funding.json');
  let previous=0, fundingAfter=last+66*minute+50000;
  while(now()<deadline-25000) {
    assert(!existsSync(stop),'Access denied, stopped');
    plan();
    const at=now();
    const available=[...pending.values()].filter(x=>attempts.get(x.id).after<=at)
      .sort((a,b)=>a.due-b.due || a.item.bar-b.item.bar);
    for(const target of available) {
      if(now()>=deadline-25000 || existsSync(stop)) break;
      await resolveOne(target);
    }
    if(previous!==completed.size) {
      previous=completed.size;
      console.log(new Date().toISOString(),'receipts',issued.size,'pairs',completed.size);
    }
    if(now()>=fundingAfter && !existsSync(fundingPath) && now()<deadline-10000) {
      const pages=[];
      try {
        const data=await read(funding,pages);
        assert(data.length>0 && data.every(d=>d.instId===symbol && epoch(+d.fundingTime)
          && d.realizedRate!=='' && Number.isFinite(+d.realizedRate)));
        record(fundingPath,{pages});
      } catch(error) {
        fundingAfter=now()+60000;
        console.log('funding lookup pending',error.message);
      }
    }
    if(mode==='once') break;
    if(now()>=last+cut && !pending.size && existsSync(fundingPath)) break;
    await wait(12000);
  }
  console.log('Completed local lookup',new Date().toISOString(),completed.size);
}

if(process.argv[1] && resolve(process.argv[1])===fileURLToPath(import.meta.url)) {
  assert(process.argv.length===4 && ['once','finish'].includes(process.argv[3]),'settle.mjs <bundle> once|finish');
  await run(resolve(process.argv[2]),process.argv[3]);
}
