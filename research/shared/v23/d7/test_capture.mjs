// Never point the simulator at a real ledger. Use a fresh, isolated export and remove it on exit.
import assert from 'node:assert/strict';
import {writeFileSync,mkdtempSync,readFileSync,readdirSync,rmSync} from 'node:fs';
import {createHash} from 'node:crypto';
import {tmpdir} from 'node:os';
import {join} from 'node:path';
import {execFileSync} from 'node:child_process';
import {fileURLToPath,pathToFileURL} from 'node:url';
const here=fileURLToPath(new URL('.',import.meta.url));
const last=Date.parse('2027-01-01T15:00:00+08:00');
if(process.argv[2]==='fixture') {
  const run=process.argv[3];
  assert(run.includes('test-d7-'));
  const mode=process.argv[4];
  const real=Date.now, start=real();
  Date.now=()=>last+(mode==='late'?100000:mode==='aux'?55000:5000)+real()-start;
  const candles=Array.from({length:289},(_,i)=>[String(last-(1+i)*300000),
    '50000','50002','49998','50000','100','10','500000','1']);
  const idx=candles.slice(0,97).map(row=>row.slice(0,5).concat('1'));
  globalThis.fetch=async url=>{
    const urlPath=new URL(url).pathname;
    const reply=data=>Response.json({code:'0',data});
    if(mode==='denied') return new Response('',{status:451});
    if(urlPath.endsWith('/time')) return reply([{ts:String(Date.now())}]);
    if(urlPath.endsWith('/candles')) return reply(candles);
    if(urlPath.endsWith('/index-candles')) return reply(mode==='aux'?idx.slice(1):idx);
    if(urlPath.endsWith('/mark-price-candles')) return reply(idx);
    if(urlPath.endsWith('/trades')) return reply([{instId:'BTC-USDT-SWAP',tradeId:'123',
      ts:String(Date.now()-100),px:'50000.1',sz:'10'}]);
    throw Error('Forbidden in offline test');
  };
  process.argv=[process.execPath,join(run,'capture.mjs'),'observe'];
  await import(pathToFileURL(process.argv[1]));
} else {
  for(const mode of ['ok','aux','late','denied']) {
    const tmp=mkdtempSync(join(tmpdir(),'test-d7-'));
    try {
      const run=join(tmp,'non-production');
      execFileSync('python',['-B','prepare.py',run],{cwd:here});
      const execute=()=>execFileSync(process.execPath,[process.argv[1],'fixture',run,mode],
        {stdio:'pipe',timeout:10000});
      if(mode==='denied') {
        assert.throws(execute,/Access denied/);
        assert.equal(JSON.parse(readFileSync(join(run,'public-api-stop.json'))).status,451);
      } else execute();
      const issued=mode==='ok'||mode==='aux';
      assert.equal(readdirSync(join(run,'issues')).length,issued?1:0);
      assert.equal(readdirSync(join(run,'receipts')).length,issued?1:0);
      assert.equal(readdirSync(join(run,'missing')).length,mode==='late'?265:264);
      const audit=()=>JSON.parse(execFileSync(process.execPath,[join(here,'verify.mjs'),run],{stdio:'pipe'}));
      assert.equal(audit().verified,issued?1:0);
      if(issued) {
        const name='okx-'+last+'.json';
        const raw=readFileSync(join(run,'issues',name));
        const issue=JSON.parse(raw), receipt=JSON.parse(readFileSync(join(run,'receipts',name)));
        assert(receipt.valid && receipt.issued===issue.issued && issue.issued>=last && issue.issued<last+90000);
        assert.equal(!!issue.g3,mode==='ok');
        assert.equal(!!issue.auxFailure,mode==='aux');
        assert(issue.g2 && issue.calls.length===3);
        for(const call of issue.calls) assert.equal(call.due,issue.issued+call.minutes*60000);
        execute();
        assert.deepEqual(readFileSync(join(run,'issues',name)),raw);
        if(mode==='ok') {
          const corrupt=fn=>{
            const copy=structuredClone(issue);
            fn(copy);
            const bytes=JSON.stringify(copy)+'\n';
            const digest=createHash('sha256').update(bytes).digest('hex');
            writeFileSync(join(run,'issues',name),bytes);
            writeFileSync(join(run,'receipts',name),JSON.stringify({...receipt,hash:digest}));
            assert.throws(audit);
          };
          corrupt(x=>x.quote.trade_id++);
          corrupt(x=>x.quote.clock.serverAt+=20);
          corrupt(x=>x.source[1].body+=' ');
          corrupt(x=>x.calls[0].due++);
          corrupt(x=>x.calls[1].g3=1);
        }
      }
    } finally {
      rmSync(tmp,{recursive:true,force:true});
    }
  }
  console.log('PASS isolated dry run, auxiliary input failure, no late backfill, no overwrite, public API denial');
}
