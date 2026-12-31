// One finite, interactive research run. No scheduler, user storage, trading or uploads.
import assert from 'node:assert/strict';
import {existsSync,mkdirSync,readFileSync,writeFileSync} from 'node:fs';
import {setTimeout as wait} from 'node:timers/promises';
import {directionMarket,quote,exchangeTime} from './baseline/market.mjs';
import {issueWindow} from './baseline/ledger.mjs';
import {assetKey,baseCommit,calls,candidate,first,last,lock,original,predict,
        root,scope,sha,slots,symbol,urls,venue} from './protocol.mjs';

process.chdir(root);
process.umask(0o077);
const now=Date.now;
const command=process.argv.slice(2);
assert(command.length===1 && ['check','observe'].includes(command[0]),'Use check or observe');
if(command[0]==='check') {
  console.log({scope,baseCommit,lock,first,last,slots:slots.length});
  process.exit(0);
}
const dirs=['attempts','issues','missing','receipts','errors'];
for(const dir of dirs) mkdirSync(dir,{recursive:true});
const stop='public-api-stop.json';
assert(!existsSync(stop),'Previous request denied');
function save(path,obj) {
  const data=JSON.stringify(obj)+'\n';
  writeFileSync(path,data,{flag:'wx',mode:0o600,flush:true});
  return sha(data);
}
let blockedUntil=0;
async function observe(bar,attempt) {
  const path=urls(bar), started=now(), deadline=bar+issueWindow, source=[];
  const name=assetKey(bar), attemptFile=bar+'-'+attempt+'.json';
  const meta={scope,baseCommit,lock,venue,symbol,bar,attempt,started,slot:slots.indexOf(bar)+1};
  const startSha=save('attempts/'+attemptFile,meta);
  async function collect(url,opt={}) {
    assert(Object.values(path).includes(url),'Outside permitted public inputs');
    const requested=now();
    assert(requested>=bar && requested<deadline-1000 && !existsSync(stop) && requested>=blockedUntil,
      'No time left for this request or endpoint paused');
    const record={url,requested};
    source.push(record);
    const signal=AbortSignal.timeout(Math.min(6000,deadline-requested-600));
    const res=await fetch(url,{cache:'no-store',credentials:'omit',redirect:'error',
      referrerPolicy:'no-referrer',signal:opt.signal?AbortSignal.any([opt.signal,signal]):signal});
    record.status=res.status;
    if([401,403,418,451].includes(res.status)) {
      save(stop,{bar,url,status:res.status,at:now()});
      throw Error('Access denied '+res.status);
    }
    if(res.status===429) {
      const h=res.headers.get('retry-after');
      const until=Number.isFinite(+h)?now()+Number(h)*1000:Date.parse(h);
      blockedUntil=Math.max(now()+60000,Number.isFinite(until)?until:0);
      throw Error('Rate limited');
    }
    if(!res.ok || res.redirected || res.status!==200) throw Error('HTTP '+res.status);
    const body=await res.text();
    record.received=now();
    assert(body.length<=150000);
    record.sha256=sha(body);
    record.body=body;
    const data=JSON.parse(body);
    if(data.code==='50011') blockedUntil=now()+60000;
    if(data.code!=='0' || !Array.isArray(data.data)) throw Error('OKX '+data.code);
    return new Response(body);
  }
  let result;
  try {
    const snapshot=await directionMarket(venue,collect);
    const baseline=original(snapshot,bar);
    let d7=null,auxFailure=null;
    try {
      await collect(path.index);
      await collect(path.mark);
      d7=candidate(snapshot,source);
    } catch(err) {
      if((attempt<7 && now()-bar<50000) || existsSync(stop) || now()<blockedUntil) throw err;
      auxFailure=err.message;
    }
    const ready=now();
    const origin=await quote(venue,collect);
    const prediction=predict(baseline,d7,origin);
    const issued=exchangeTime(venue,collect);
    const deviceIssued=now();
    const outcomes=calls(prediction,origin,issued);
    assert(issued<deadline-500 && deviceIssued<deadline-500 && Math.abs(deviceIssued-issued)<=3500);
    assert(ready<=origin.clock.deviceReceivedAt && origin.clock.deviceReceivedAt<=deviceIssued);
    result={...meta,startSha,status:'issued',asOf:snapshot.asOf,barsReceived:snapshot.receivedAt,
      ready,deviceIssued,issued,auxFailure,quote:origin,...prediction,calls:outcomes,source};
  } catch(err) {
    save('errors/'+attemptFile,{...meta,startSha,failed:now(),reason:err.message,source});
    console.log('attempt',bar,attempt,err.message);
    return false;
  }
  const file='issues/'+name;
  const hash=save(file,result);
  const saved=now();
  const savedExchange=exchangeTime(venue,collect);
  const valid=saved<deadline && savedExchange!==null && savedExchange>=result.issued && savedExchange<deadline;
  const receipt={bar,file,hash,lock,issued:result.issued,saved,savedExchange,valid};
  const receiptHash=save('receipts/'+name,receipt);
  console.log(JSON.stringify({slot:meta.slot,bar,issued:result.issued,saved,valid,candidate:!!result.g3,hash,receiptHash}));
  return true;
}
for(const bar of slots) {
  const name=assetKey(bar), due=bar+issueWindow;
  if(existsSync('issues/'+name) || existsSync('missing/'+name)) continue;
  if(existsSync(stop)) throw Error('Access denied, stopped');
  const target=Math.max(bar+4500,blockedUntil);
  // Use short waits so a machine suspend does not start an old slot after wake.
  while(now()<target) await wait(Math.min(30000,Math.max(1,target-now())));
  let attempt=1;
  while(existsSync('attempts/'+bar+'-'+attempt+'.json')) attempt++;
  while(now()<due-3000 && attempt<=9) {
    if(await observe(bar,attempt)) break;
    if(existsSync(stop)) throw Error('Access denied, stopped');
    attempt++;
    await wait(Math.max(0,Math.min(due-now(),Math.max(4200,blockedUntil-now()))));
  }
  if(!existsSync('issues/'+name)) {
    const reason=attempt>1?'no valid receipt inside window':'missed window';
    save('missing/'+name,{scope,venue,symbol,bar,lock,reason,recorded:now()});
    console.log('missing',bar,reason);
  } else {
    const receipt='receipts/'+name;
    assert(existsSync(receipt) && JSON.parse(readFileSync(receipt)).bar===bar);
  }
}
console.log('End of fixed window',now());
