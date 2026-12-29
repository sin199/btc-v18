// Run the exact packaged script with a simulated DOM, public historical bars and no network.
import assert from "node:assert/strict";
import {webcrypto} from "node:crypto";
import {readFileSync} from "node:fs";
import {gunzipSync} from "node:zlib";
import vm from "node:vm";

const path=process.argv[2];
if (!path) throw Error("Pass the generated V23-D5.html");
const html=readFileSync(path,"utf8");
const js=html.match(/<script>\s*([\s\S]+?)<\/script>/)[1];
assert.equal(html.match(/<script/g).length,1);
assert.ok(!/src=["']\.\/|href=["']\.\//.test(html));
const read=p=>readFileSync(new URL(p,import.meta.url),"utf8");
const tables=p=>{
  const [header,...lines]=gunzipSync(readFileSync(new URL(p,import.meta.url))).toString().trim().split(/\r?\n/);
  const keys=header.split(",");
  return lines.map(line=>Object.fromEntries(line.split(",").map((v,i)=>[keys[i],keys[i]==="strong"?v==="True":Number(v)])));
};
const inputs={},rows={};
for (const venue of ["okx","bn"]) {
  inputs[venue]=tables("../joint-target/inputs/"+venue+".csv.gz");
  rows[venue]=tables("../d5/results/"+venue+"/recent.csv.gz");
  for (const dir of ["./frozen/","../forward/weights/","../d5/weights/"]) {
    assert.ok(js.includes(JSON.stringify(read(dir+venue+".json"))));
  }
}
const focus=rows.okx.find(x=>x.h===60 && x.d1!==x.d5 && x.t>inputs.okx[1200].t);
async function exercise(bar, expectedVenue) {
  const hashes=new Set();
  let now=bar+6200;
  let blocked=false;
  const calls=[], fail=[];
  async function api(url,opts) {
    const u=new URL(url), p=u.searchParams, okx=u.hostname==="www.okx.com";
    const venue=okx?"okx":"bn", bars=inputs[venue];
    calls.push(u.pathname);
    try {
      assert.ok(okx || u.hostname==="fapi.binance.com");
      assert.equal(u.protocol,"https:");
      assert.equal(opts.credentials,"omit");
      assert.equal(opts.cache,"no-store");
      assert.equal(opts.redirect,"error");
      if (blocked && venue==="bn") return new Response(null,{status:403});
      const send=data=>Response.json(okx?{code:"0",data}:data);
      if (u.pathname.endsWith("/time")) return send(okx?[{ts:String(now)}]:{serverTime:now});
      const limit=Number(p.get("limit"));
      if (okx) assert.equal(p.get("instId"),"BTC-USDT-SWAP");
      else assert.equal(p.get("symbol"),"BTCUSDT");
      const price=bars.find(x=>x.t===bar).close;
      if (u.pathname.endsWith("/trades")) {
        assert.equal(limit,1);
        return send(okx?[{instId:"BTC-USDT-SWAP",tradeId:"9876543",ts:String(now-30),px:String(price),sz:"1"}]:
          [{id:8765432,time:now-22,price:String(price),qty:"1"}]);
      }
      assert.match(u.pathname,/(candles|klines)$/);
      if (limit===1 && !p.has("after") && !p.has("endTime")) {
        // Controlled in-progress bar, never used by the direction engine.
        const values=[bar,price,price,price,price];
        return send(okx?[[...values,100,1,price,"0"].map(String)]:[[...values,1,bar+299999,price]]);
      }
      const end=okx?Number(p.get("after")):Number(p.get("endTime"))+1;
      const selected=bars.filter(c=>c.t<=end).slice(-limit);
      assert.equal(selected.length,limit);
      const data=selected.map(b=>{
        const common=[b.t-300000,b.open,b.high,b.low,b.close];
        const value=b.close*b.volume;
        return okx?[...common,b.volume*100,b.volume,value,"1"].map(String):
          [...common,b.volume,b.t-1,value];
      });
      return send(okx?data.reverse():data);
    } catch (error) {
      fail.push([url,error.message]);
      throw error;
    }
  }
  const objects=new Map(), keys=new Map(), mem=new Map(), listeners=new Map();
  const storage={get length(){return mem.size},key:j=>[...mem.keys()][j]??null,
    getItem:k=>mem.get(k)??null,setItem:(k,v)=>mem.set(k,v)};
  const venueButtons=["okx","bn"].map(venue=>({dataset:{venue},setAttribute(){}}));
  const replay=[{},{}];
  const canvasOps=[];
  const brush=new Proxy({createLinearGradient(){return {addColorStop(){}};}},{
    get:(target,k)=>target[k]??((...args)=>{canvasOps.push([k,...args])})});
  const ids=Array.from(html.matchAll(/\bid="([^"]+)"/g),m=>m[1]);
  for(const id of ids) keys.set(id,{textContent:"",hidden:false,style:{},
    getBoundingClientRect:()=>({left:10,right:360,top:110,bottom:230,width:350,height:120}),
    getContext:()=>brush});
  const $=id=>{assert.ok(keys.has(id),id);return keys.get(id)};
  let clicked;
  const document={
    baseURI:"file:///home/test/V23%20%E6%96%B9%E5%90%91.html",visibilityState:"visible",getElementById:$,
    querySelectorAll:q=>q==="[data-venue]"?venueButtons:q==="[data-replay]"?replay:[],
    addEventListener:(k,v)=>listeners.set(k,v),
    createElement:tag=>{assert.equal(tag,"a");return {click(){clicked=this.href}}}
  };
  class LocalURL extends URL {
    static createObjectURL(blob) { const k="blob:test/"+objects.size;objects.set(k,blob);return k }
    static revokeObjectURL(k) {objects.delete(k)}
  }
  class Clock extends Date {static now(){return now;}}
  let tick;
  const env={document,URL:LocalURL,window:{innerWidth:376,innerHeight:680,addEventListener(){}},
    localStorage:storage,navigator:{},Date:Clock,Intl,AbortController,AbortSignal,TextDecoder,Uint8Array,Blob,
    crypto:{subtle:{digest:async(algo,data)=>{
      const result=await webcrypto.subtle.digest(algo,data);
      hashes.add(Buffer.from(result).toString("hex"));
      return result;
    }}},
    Response,fetch:api,requestAnimationFrame:fn=>setImmediate(fn),setInterval:fn=>{tick=fn},
    setTimeout,clearTimeout};
  vm.runInNewContext(js,env,{timeout:4000});
  const report=await objects.get(replay[0].href).text();
  assert.ok(report.includes("关闭本页可返回方向看板"));
  assert.equal(report,read("../d5/V23-D5.html").replace('<a href="./index.html">返回方向看板 ↗</a>',
    '<span class="muted">关闭本页可返回方向看板</span>'));
  const wait=async(test)=>{
    const deadline=Date.now()+4000;
    while (!test() && Date.now()<deadline) await new Promise(done=>setTimeout(done,4));
    if (!test()) console.log("errors",fail.slice(0,2),$("dir-note").textContent,$("feed").textContent,$("reason").textContent);
    assert.ok(test());
  };
  const value=k=>JSON.parse(mem.get(k)??"null");
  for (const [i,key] of ["okx","bn"].entries()) {
    if (i) venueButtons[i].onclick();
    const start="v23-forward-v1/issue/"+key+"/"+bar;
    await wait(()=>value(start)?.d5 && hashes.size===3*(i+1));
    const record=value(start);
    if (key===expectedVenue) {
      const plan="v23-forward-v1/plan/"+key+"/"+bar;
      await wait(()=>value(plan));
      assert.equal(value(plan).signal.side,-1);
      assert.equal(value(plan).status,"pending_open");
      assert.equal(value(plan).signal.plan.wait_start,bar);
    }
    assert.equal(record.quote.venue,key);
    assert.equal(record.firstVisibleAt,now);
    const expected=rows[key].filter(z=>z.t===bar);
    assert.deepEqual(record.d5.directions,expected.map(r=>r.d5));
    assert.deepEqual(record.calls.map(c=>c.direction),expected.map(r=>r.d1));
    for (const r of expected){
      const used=key==="okx"?r.d5:r.d1;
      const picked=r.strong && r.d5===r.d1 && (key==="bn"||r.h!==60);
      assert.equal($("dir-"+r.h).textContent,used===1?"看涨":"看跌");
      assert.equal($("quality-"+r.h).textContent.includes("精选"),picked);
    }
    assert.match($("feed").textContent,/闭合行情已核验/);
    assert.match($("next-direction").textContent,/距下次收盘 4 分 54 秒/);
    assert.equal(record.quote.price,expected[0].start);
    assert.deepEqual(fail,[]);
  }
  assert.ok(canvasOps.some(x=>x[0]==="lineTo"));
  $("export").onclick();
  const data=JSON.parse(await objects.get(clicked).text());
  assert.equal(data.schema,2);
  assert.equal(data.markets.length,2);
  assert.deepEqual(data.markets.map(m=>m.issues.length),[1,1]);
  assert.deepEqual(data.markets.map(m=>m.issues[0].calls[2].shown.model),["D5","D1"]);
  assert.ok(calls.length>18 && !calls.some(s=>s.endsWith(".json")));
  assert.ok(typeof tick==="function");
  // A refusal must suppress stale cards even if the previous quote is still fresh.
  blocked=true;
  now+=2100;
  tick();
  await wait(()=>$("feed").textContent.includes("403"));
  assert.equal($("dir-60").textContent,"待核验");
  assert.equal($("trade").textContent,"—");
  assert.equal($("refresh").disabled,true);
  assert.match($("dir-note").textContent,/访问受限/);
  assert.match($("next-direction").textContent,/已暂停/);
  const before=calls.length;
  for (let i=0;i<4;i++){now+=300000; tick();}
  $("refresh").onclick();
  await new Promise(done=>setImmediate(done));
  assert.equal(calls.length,before);
  assert.equal(replay[0].href.startsWith("blob:"),true);
  assert.deepEqual(fail,[]);
}
await exercise(focus.t);
await exercise(1797901800000,"okx");
await exercise(1797901500000,"bn");
console.log("PASS one file, 6 weight checksums, both markets, 289/1152 bars, conditional paths, direction cards, replay, chart, JSON and HTTP refusal, no network");
