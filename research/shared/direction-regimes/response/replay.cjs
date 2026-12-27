'use strict';

// Read only. No network, writable data directory, exchange or third-party package required.
const {parents,check} = require('./base.cjs');
const {lock} = require('./lock.cjs');
const {grade} = require('./grade.cjs');
const {receipt} = require('./receipt.cjs');
const {audit} = require('./verify.cjs');
const {verifyReceipt} = require('./audit_receipt.cjs');
const {test} = require('./test.cjs');

function replay(input, files) {
  let count=0;
  function verify(rel, actual) {
    const expected=typeof files==='function'?files(rel):files[rel];
    check(actual===expected,'output mismatch at '+rel);
    count++;
  }
  const checkDir=(dir,data)=>{
    for (const [file,s] of Object.entries(data)) verify(dir+'/'+file,s);
  };
  const locked=lock(input);
  checkDir('locked',locked);
  const checks=test(input,locked);
  const results=grade(input,locked);
  checkDir('results',results);
  const extra=receipt(input,locked);
  checkDir('receipt',extra);
  verify('verification.json',audit(input,locked,results));
  verify('receipt_check.json',verifyReceipt(input,locked,extra,results));
  check(count===17,'incomplete replay');
  return {matched:count,checks,decision:JSON.parse(results['decision.json'])};
}

function fromDisk(root) {
  const fs=require('node:fs'),path=require('node:path');
  const {gunzipSync}=require('node:zlib');
  const {createHash}=require('node:crypto');
  const inputs=parents.map(([rel,sha])=>{
    const blob=fs.readFileSync(path.join(root,'..',rel));
    check(createHash('sha256').update(blob).digest('hex')===sha,'parent hash '+rel);
    return gunzipSync(blob).toString('utf8');
  });
  return replay(i=>inputs[i],rel=>fs.readFileSync(path.join(root,rel),'utf8'));
}

module.exports={replay,fromDisk};
if(require.main===module) console.log(JSON.stringify(fromDisk(__dirname),null,2));
