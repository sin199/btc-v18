'use strict';

// Read-only offline entry point. All input paths are relative to direction-regimes.
const {parents,check}=require('../response/base.cjs');
const {pins}=require('./source.cjs');
const {lock}=require('./model.cjs');
const {grade}=require('./grade.cjs');
const {audit}=require('./verify.cjs');
const {clock}=require('./clock.cjs');
const {rebuild}=require('./audit_model.cjs');
const {verifyClock}=require('./audit_clock.cjs');
const {tests}=require('./test.cjs');
const sources={...pins,2:parents[2]};

function replay(input,artifacts) {
  let n=0;
  function same(key,s) {
    const ref=typeof artifacts==='function'?artifacts(key):artifacts[key];
    check(ref===s,'difference at '+key);
    n++;
  }
  function directory(name,files) {
    for(const [k,s] of Object.entries(files)) same(name+'/'+k,s);
  }
  const locked=lock(input);
  directory('locked',locked);
  const test=tests(input,locked);
  const results=grade(input,locked);
  directory('results',results);
  same('verification.json',audit(input,locked,results));
  const crossed=clock(input,locked);
  directory('clock',crossed);
  const {out}=rebuild(input,locked);
  same('clock_check.json',verifyClock(out,crossed,results));
  check(n===18,'output count');
  return {matched:n,test,decision:JSON.parse(results['decision.json'])};
}

function fromDisk(root) {
  const fs=require('node:fs'),path=require('node:path'),crypto=require('node:crypto');
  const {gunzipSync}=require('node:zlib');
  const texts={};
  for (const [key,[rel,expected]] of Object.entries(sources)) {
    const bytes=fs.readFileSync(path.join(root,'..',rel));
    // The old aggregate quotes have a published Git blob identifier.
    const h=expected.length===40?crypto.createHash('sha1').update('blob '+bytes.length+'\0'):
      crypto.createHash('sha256');
    check(h.update(bytes).digest('hex')===expected,'input mismatch at '+rel);
    texts[key]=(rel.endsWith('.gz')?gunzipSync(bytes):bytes).toString('utf8');
  }
  return replay(k=>texts[k],file=>fs.readFileSync(path.join(root,file),'utf8'));
}

module.exports={replay,fromDisk,sources};
if(require.main===module) console.log(JSON.stringify(fromDisk(__dirname),null,2));
