// Price only after a durable receipt. Three same-venue public trade queries per target.
import assert from 'node:assert/strict';
import {createHash, randomUUID} from 'node:crypto';
import {existsSync, linkSync, readFileSync, readdirSync, unlinkSync, writeFileSync} from 'node:fs';
import {join, resolve} from 'node:path';
import {setTimeout as wait} from 'node:timers/promises';
import {offsets, prove} from '../d7/settle.mjs';

const sample = JSON.parse(readFileSync(new URL('sample.json', import.meta.url),'utf8'));
const FIRST = Date.parse(sample.first), LAST = Date.parse(sample.last), CUT = Date.parse(sample.lookupCutoff);
const BAR = 300000, MINUTE = 60000;
const BASE = 'https://www.okx.com/api/v5/market/history-trades?instId=BTC-USDT-SWAP&type=';
const offsetsSet = new Set(offsets);
const sha = bytes => createHash('sha256').update(bytes).digest('hex');
const decode = path => JSON.parse(readFileSync(path,'utf8'));
const now = Date.now;
const run = process.argv[2];
assert(run && ['once','finish'].includes(process.argv[3]));
const folder = resolve(run);
const manifest = decode(join(folder,'release.json'));
assert.equal(manifest.sampleSha256, sha(readFileSync(new URL('sample.json', import.meta.url))));
const output = join(folder,'pairs'), errors = join(folder,'pair-errors');
const stop = join(folder,'stop.json');
const stopped = join(folder,'settlement-stop.json');
const lock = join(folder,'settlement.lock');
const waiting = new Map(), confirmed = new Map();

function save(path,item) {
  const temp = path + '.' + randomUUID() + '.tmp';
  try {
    writeFileSync(temp, JSON.stringify(item)+'\n', {flag:'wx', mode:0o600, flush:true});
    linkSync(temp,path);
  } finally {
    if(existsSync(temp)) unlinkSync(temp);
  }
}

function schedule() {
  for(const name of readdirSync(join(folder,'receipts')).filter(name=>/^\d{13}\.json$/.test(name)).sort()) {
    if(confirmed.has(name)) continue;
    const receipt = decode(join(folder,'receipts',name));
    const bytes = readFileSync(join(folder,'issues',name));
    assert.equal(sha(bytes),receipt.issueSha256);
    const item = JSON.parse(bytes);
    const {bar,issueAt,start} = item;
    assert(name===bar+'.json' && item.release===manifest.release && bar>=FIRST && bar<=LAST && bar%BAR===0);
    confirmed.set(name,receipt.valid);
    if(!receipt.valid) continue;
    assert(receipt.bar===bar && item.deviceIssueMs<=receipt.deviceSavedMs &&
      receipt.deviceSavedMs<bar+90000 && issueAt<=receipt.savedExchangeMs &&
      receipt.savedExchangeMs<bar+90000 && bar<=start.t && start.t<=start.receivedAt &&
      start.receivedAt<=issueAt && issueAt-start.t<=5000 && start.venue==='okx');
    for(const offset of offsetsSet) {
      const label=bar+'-'+String(offset).padStart(2,'0');
      if(existsSync(join(output,label+'.json'))) continue;
      const due = issueAt+offset*MINUTE;
      let attempts=0, after=due+19000;
      for(let i=1;i<=3;i++) {
        const f=join(errors,label+'-'+i+'.json');
        if(!existsSync(f)) break;
        attempts=i;
        after=decode(f).failed+(i===1?15000:90000);
      }
      if(attempts<3) waiting.set(label,{bar, issueAt, label, due, offset, start,
        issueSha256:receipt.issueSha256, attempts, after});
    }
  }
}

let next=0;
async function page(url,pages) {
  assert(url.startsWith(BASE));
  if(now()<next) await wait(next-now());
  assert(now()<CUT-6500 && !existsSync(stop) && !existsSync(stopped),'capture or request stopped');
  const requested=now();
  next=requested+650;
  const r=await fetch(url,{credentials:'omit',redirect:'error',cache:'no-store',referrerPolicy:'no-referrer',
        signal:AbortSignal.timeout(6000)});
  if([401,403,418,451].includes(r.status)) save(stopped,{at:now(),url,status:r.status});
  if(r.status===429) next=now()+60000;
  assert(r.status===200 && !r.redirected,'history HTTP '+r.status);
  const body=await r.text(), received=now();
  assert(body.length<30000 && received<=CUT);
  const doc=JSON.parse(body);
  if(doc.code==='50011') next=now()+60000;
  assert(doc.code==='0' && Array.isArray(doc.data),'history exchange error '+doc.code);
  pages.push({url,requested,received,status:r.status,sha256:sha(body),body});
  return doc.data;
}

async function settle(t) {
  const {bar,issueAt,due,offset,issueSha256,start,label}=t;
  const pages=[];
  const summary={bar,issueAt,due,offset,issueSha256,pages};
  let pair;
  try {
    pair = await prove(due,start,url=>page(url,pages));
    assert(pair.next.t<=pages[0].requested && pages.at(-1).received<=CUT,'subsequent trade evidence');
  } catch(e) {
    t.attempts++;
    const failed=now();
    save(join(errors,label+'-'+t.attempts+'.json'),{...summary,failed,error:e.message.slice(0,220)});
    console.log('unpriced',label,t.attempts,e.message.slice(0,130));
    if(t.attempts===3) waiting.delete(label);
    else t.after=failed+(t.attempts===1?15000:90000);
    return false;
  }
  save(join(output,label+'.json'),{...summary,...pair});
  waiting.delete(label);
  return true;
}

writeFileSync(lock, String(process.pid), {flag:'wx',mode:0o600});
try {
  let settled=0;
  while(now()<CUT-20000 && !existsSync(stop) && !existsSync(stopped)) {
    schedule();
    let changed=0;
    const eligible=[...waiting.values()].filter(t=>t.after<=now())
      .sort((a,b)=>a.due-b.due || a.bar-b.bar);
    for(const item of eligible) {
      if(now()>=CUT-20000 || existsSync(stop) || existsSync(stopped)) break;
      if(await settle(item)) changed++;
    }
    settled+=changed;
    if(changed) console.log(JSON.stringify({received:confirmed.size,resolvedThisRun:settled,waiting:waiting.size}));
    if(process.argv[3]==='once' || (now()>LAST+67*MINUTE && !waiting.size)) break;
    await wait(5000);
  }
  console.log('finished',new Date().toISOString(),settled);
} finally {
  unlinkSync(lock);
}
