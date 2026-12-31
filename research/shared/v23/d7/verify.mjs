// Rebuild predictions only from immutable, recorded responses. Never sign or fetch.
import assert from 'node:assert/strict';
import {execFileSync} from 'node:child_process';
import {mkdtempSync,readFileSync,existsSync,readdirSync,rmSync} from 'node:fs';
import {tmpdir} from 'node:os';
import {join,resolve} from 'node:path';
import {fileURLToPath,pathToFileURL} from 'node:url';
import {checkIssue,offsets,prove} from './settle.mjs';

const directory=fileURLToPath(new URL('.',import.meta.url));
const positive=x=>Number.isFinite(+x) && +x>0;
const epoch=x=>Number.isSafeInteger(x) && x>0;
const load=path=>JSON.parse(readFileSync(path));
const same=(left,right)=>assert.deepEqual(JSON.parse(JSON.stringify(left)),right);
const fundingURL='https://www.okx.com/api/v5/public/funding-rate-history?instId=BTC-USDT-SWAP&limit=10';

function checkPage(p,sha,expected,from,to) {
  assert.equal(p.url,expected);
  assert(epoch(p.requested) && epoch(p.received) && p.requested>=from && p.requested<=p.received && p.received<=to);
  assert(p.status===200 && p.sha256===sha(p.body));
  const data=JSON.parse(p.body);
  assert(data.code==='0' && Array.isArray(data.data) && data.data.length>0);
  return data.data;
}

function candles(raw,bar) {
  const rows=raw.map(r=>{
    assert(r.length===9 && r[8]==='1' && r.slice(0,8).every(positive));
    const [open,high,low,close]=r.slice(1,5).map(Number);
    const volume=+r[6], vwap=+r[7]/volume;
    assert(low<=Math.min(open,close) && high>=Math.max(open,close) && low-.01<=vwap && vwap<=high+.01);
    return {t:+r[0]+300000,open,high,low,close,volume};
  }).sort((a,b)=>a.t-b.t);
  assert.equal(rows.length,289);
  assert(rows.every((b,i)=>b.t===bar-(288-i)*300000));
  return rows;
}

function clock(p,sha,url,from,to) {
  const page=checkPage(p,sha,url,from,to);
  assert(page.length===1);
  const ms=+page[0].ts;
  assert(epoch(ms) && p.received-p.requested<=2502 && ms>=p.requested-2002 && ms<=p.received+2002);
  return ms;
}

function trade(r) {
  assert(r.instId==='BTC-USDT-SWAP' && epoch(+r.ts) && epoch(+r.tradeId) && positive(r.px) && positive(r.sz));
  return {trade_id:+r.tradeId,t:+r.ts,price:+r.px};
}

export function verifyIssue(folder,bar,protocol) {
  const {assetKey,lock,urls,sha,original,candidate,predict,calls,baseCommit,scope}=protocol;
  const name=assetKey(bar), path=join(folder,'issues',name);
  const bytes=readFileSync(path), issue=JSON.parse(bytes), receipt=load(join(folder,'receipts',name));
  const verified=checkIssue(receipt,bytes);
  assert.equal(verified.bar,bar);
  assert.equal(receipt.file,'issues/'+name);
  assert.equal(verified.hash,sha(bytes));
  const {venue,symbol,attempt,source:p,started,ready,deviceIssued,issued,slot,quote:q,asOf,barsReceived}=issue;
  const meta={scope,baseCommit,lock,venue,symbol,bar,attempt,started,slot};
  const attemptBytes=readFileSync(join(folder,'attempts',bar+'-'+attempt+'.json'));
  assert.deepEqual(JSON.parse(attemptBytes),meta);
  for(const [key,value] of Object.entries(meta)) assert.equal(issue[key],value);
  assert.equal(issue.startSha,sha(attemptBytes));
  assert(epoch(attempt) && attempt<=9 && epoch(started) && bar<=started && epoch(ready) &&
         ready<=deviceIssued && Math.abs(issued-deviceIssued)<=3500);
  const route=urls(bar);
  const before=clock(p[0],sha,route.time,started,ready);
  const bars=candles(checkPage(p[1],sha,route.candles,p[0].received,ready),bar);
  const after=clock(p[2],sha,route.time,p[1].received,ready);
  assert(before>=bar && before<=after && after===asOf && epoch(barsReceived) &&
      Math.abs(barsReceived-after-(p[2].received-p[2].requested)/2)<=4);
  const snapshot={venue,asOf,bars,receivedAt:barsReceived};
  const part=original(snapshot,bar);
  const i=p.findIndex(s=>s.url===route.trade);
  assert([4,5].includes(i));
  let d7=null;
  for(let j=3;j<i;j++) {
    assert.equal(p[j].url,j===3?route.index:route.mark);
    assert(epoch(p[j].requested) && p[j].requested>=p[j-1].received && p[j].requested<=ready);
  }
  if(issue.g3!==null) {
    assert(!issue.auxFailure && i===5);
    checkPage(p[3],sha,route.index,p[2].received,ready);
    checkPage(p[4],sha,route.mark,p[3].received,ready);
    d7=candidate(snapshot,p);
  } else {
    assert(typeof issue.auxFailure==='string' && issue.auxFailure.length>0);
    assert.throws(()=>candidate(snapshot,p));
  }
  const first=checkPage(p[i],sha,route.trade,ready,deviceIssued);
  assert.equal(first.length,1);
  let latest=trade(first[0]), j=i;
  if(j+1<p.length) {
    const list=checkPage(p[i+1],sha,route.recent,p[i].received,deviceIssued).map(trade)
      .sort((a,b)=>a.trade_id-b.trade_id);
    assert(list.length<=5 && list.every((t,k)=>!k ||
      (t.trade_id>list[k-1].trade_id && t.t>=list[k-1].t)));
    for(const t of list) {
      if(t.trade_id===latest.trade_id) assert.deepEqual(t,latest);
      else assert(t.trade_id<latest.trade_id?t.t<=latest.t:t.t>=latest.t);
    }
    assert(list.at(-1).trade_id>=latest.trade_id);
    latest=list.at(-1);
    j++;
  }
  let sync=p[2];
  if(j+1<p.length) {
    assert.equal(j,i+1);
    sync=p[j+1];
    assert(latest.t<=clock(sync,sha,route.time,p[j].received,deviceIssued));
    j++;
  }
  assert.equal(j+1,p.length);
  assert.deepEqual({trade_id:q.trade_id,t:q.t,price:q.price},latest);
  const c=q.clock;
  assert.equal(+JSON.parse(sync.body).data[0].ts,c.serverAt);
  assert(epoch(c.deviceClockSentAt) && epoch(c.deviceClockReceivedAt) && epoch(c.deviceReceivedAt) &&
    c.deviceClockSentAt<=sync.requested && sync.received<=c.deviceClockReceivedAt &&
    c.deviceClockReceivedAt<=c.deviceReceivedAt && p[j].received<=c.deviceReceivedAt &&
    c.deviceReceivedAt<=deviceIssued && c.roundTripMs>=0 && c.roundTripMs<=2500);
  const projected=t=>c.serverAt+c.roundTripMs/2+(t-c.deviceClockReceivedAt);
  for(const [device,exchange] of [[c.deviceReceivedAt,q.receivedAt],[deviceIssued,issued],[receipt.saved,receipt.savedExchange]]) {
    assert(Math.abs(projected(device)-exchange)<=5,'bad projected time');
  }
  const prediction=predict(part,d7,q);
  for(const k of Object.keys(prediction)) same(prediction[k],issue[k]);
  same(calls(prediction,q,issued),issue.calls);
  return verified;
}

export async function verifyPair(path,item,offset,sha) {
  const r=load(path), due=item.issued+offset*60000;
  assert(r.bar===item.bar && r.issued===item.issued && r.issueSha256===item.hash && r.due===due && r.offset===offset);
  assert.equal(r.pages.length,3);
  let i=0;
  const result=await prove(due,item.quote,url=>{
    const prev=i===0?due+19000:r.pages[i-1].received;
    return checkPage(r.pages[i++],sha,url,prev,Date.parse('2027-01-01T08:20:00Z'));
  });
  assert.deepEqual(r.previous,result.previous);
  assert.deepEqual(r.next,result.next);
  return result;
}

async function audit(folder,protocol) {
  const {sha,slots,assetKey}=protocol;
  const files={issues:[],receipts:[],missing:[],pairs:[]};
  const items=[];
  let missed=0, unreceipted=0, candidate=0;
  let previous=null;
  for(const bar of slots) {
    const name=assetKey(bar);
    const exists=key=>existsSync(join(folder,key,name));
    if(exists('missing')) {
      assert(!exists('issues')&&!exists('receipts'));
      const m=load(join(folder,'missing',name));
      assert(m.bar===bar && m.lock===protocol.lock && m.venue===protocol.venue && m.symbol===protocol.symbol);
      files.missing.push(name);
      missed++;
    }
    if(!exists('issues')) continue;
    files.issues.push(name);
    if(exists('receipts')) files.receipts.push(name);
    if(!exists('receipts') || !load(join(folder,'receipts',name)).valid) {
      unreceipted++;
      continue;
    }
    const item=verifyIssue(folder,bar,protocol);
    if(previous) assert(item.issued>previous.issued && item.quote.trade_id>previous.quote.trade_id);
    previous=item;
    items.push(item);
    candidate+=Number(!!load(join(folder,'issues',name)).g3);
    for(const offset of offsets) {
      const key=bar+'-'+String(offset).padStart(2,'0')+'.json';
      const src=join(folder,'pairs',key);
      if(!existsSync(src)) continue;
      await verifyPair(src,item,offset,sha);
      files.pairs.push(key);
    }
  }
  for(const [name,list] of Object.entries(files)) {
    const path=join(folder,name);
    assert.deepEqual(existsSync(path)?readdirSync(path).sort():[],list.sort(),name+' contains unbound files');
  }
  if(existsSync(join(folder,'funding.json'))) {
    const f=load(join(folder,'funding.json'));
    assert.equal(f.pages.length,1);
    const rows=checkPage(f.pages[0],sha,fundingURL,slots.at(-1)+66*60000,Date.parse('2027-01-01T08:20:00Z'));
    assert(rows.every(r=>r.instId===protocol.symbol && epoch(+r.fundingTime) && Number.isFinite(+r.realizedRate)));
  }
  console.log(JSON.stringify({verified:items.length,candidate,missed,unreceipted,pairs:files.pairs.length,
    pairsPlanned:offsets.length*items.length,total:slots.length,receiptChain:sha(items.map(x=>x.hash).join('\n'))}));
}

if(process.argv[1] && resolve(process.argv[1])===fileURLToPath(import.meta.url)) {
  assert.equal(process.argv.length,3,'verify.mjs <ledger>');
  const tmp=mkdtempSync(join(tmpdir(),'verify-d7-'));
  try {
    const bundle=join(tmp,'v7');
    execFileSync('python',['-B','prepare.py',bundle],{cwd:directory});
    const protocol=await import(pathToFileURL(join(bundle,'protocol.mjs')));
    await audit(resolve(process.argv[2]),protocol);
  } finally {
    rmSync(tmp,{recursive:true,force:true});
  }
}
