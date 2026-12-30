// Exercise every combination in the embedded report without network or external frameworks.
import {strict as assert} from "node:assert";
import {readFileSync,existsSync} from "node:fs";
import {resolve} from "node:path";
import {gunzipSync} from "node:zlib";
import vm from "node:vm";
import {hasHighlight,primaryModel} from "../supervised/live/d5.mjs";

const read = path => readFileSync(new URL(path,import.meta.url),"utf8");
const html = process.argv[2]?readFileSync(process.argv[2],"utf8"):read("./V23-D5.html");
assert.ok(!html.includes("/*TABLES*/"));
function node() {
  return {style:{},children:[],textContent:"",innerHTML:"",dataset:{},
    append(x){this.children.push(x)},replaceChildren(){this.children=[]},
    setAttribute(k,v){this[k]=v},focus(){this.focused=true}};
}
const ids = Array.from(html.matchAll(/\bid="([^"]+)"/g),m=>m[1]);
const elements = new Map(ids.map(k=>[k,node()]));
assert.equal(elements.size,ids.length);
const $ = key=>{assert.ok(elements.has(key),key);return elements.get(key)};
const buttons=Array.from(html.matchAll(/<button data-(\w+)="([^"]+)" aria-pressed="(\w+)"/g),
  ([,k,v,pressed])=>({...node(),dataset:{[k]:v},"aria-pressed":pressed}));
assert.equal(buttons.length,8);
for(const [id,period] of [["long","archive"],["signed","forward"]]) {
  elements.set(id,buttons.find(b=>b.dataset.window===period));
}
const document={getElementById:$,createElement:()=>node(),
  querySelectorAll:q=>buttons.filter(b=>Object.hasOwn(b.dataset,q.slice(6,-1)))};
const js=html.match(/<script>([\s\S]+?)<\/script>/)[1];
vm.runInNewContext(js,{document});
assert.equal($("rate1").textContent,"52.18%");
assert.equal($("rate5").textContent,"52.83%");
function click(k,v){
  const group=buttons.filter(b=>b.dataset[k]);
  const chosen=group.find(b=>b.dataset[k]===v);
  chosen.onclick();
  assert.deepEqual(group.filter(b=>b["aria-pressed"]==="true"),[chosen]);
}
function csv(path){
  const input=path.endsWith(".gz")?gunzipSync(readFileSync(new URL(path,import.meta.url))).toString():read(path);
  const [header,...rows]=input.trim().split(/\r?\n/);
  const fields=header.split(",");
  return rows.map(line=>Object.fromEntries(line.split(",").map((v,i)=>[fields[i],v])));
}
const percent=n=>(100*n).toFixed(2)+"%";
const n=v=>v.toLocaleString("zh-CN");
function verifyRemainder(r) {
  const line=$("remaining").textContent;
  assert.ok(!/NaN|Infinity|undefined/.test(line));
  if (+r.n===0) return assert.ok(line.includes("全部已核"));
  for (const key of ["d1","d5"]) {
    const fraction=n(+r[key])+"/"+n(+r.n);
    assert.ok(line.includes(key.toUpperCase()+" 判对 "+fraction+"（"+percent(+r[key]/+r.n)+"）"));
  }
}
const price=v=>Number(v).toLocaleString("en-US",{minimumFractionDigits:1,maximumFractionDigits:8});
let checked=0,records=0;
const phases=csv("./results/robustness/phases.csv");
function verifySelection(rows,enabled,forward=false) {
  const subset={
    all:()=>true,changed:r=>r.d1!==r.d5,fixed:r=>r.d1!==r.actual&&r.d5===r.actual,
    broken:r=>r.d5!==r.actual&&r.d1===r.actual,miss:r=>r.d5!==r.actual&&r.d1!==r.actual,
    pick:r=>r.d5===r.d1&&r.strong==="True"
  };
  assert.equal($("pick").disabled,!enabled);
  for (const [mode,test] of Object.entries(subset)) {
    if(mode==="pick"&&!enabled) continue;
    $("filter").value=mode;
    $("filter").onchange();
    const selected=rows.filter(test), max=selected.length-1;
    if(!selected.length) {
      assert.ok($("position").disabled);
      assert.equal($("position-text").textContent,"0/0");
      continue;
    }
    assert.equal($("position").max,String(max));
    assert.equal($("back").disabled,true);
    assert.ok($("focus").textContent.includes(n(max+1)+"/"+n(rows.length)));
    assert.ok($("focus").textContent.includes("D5 命中 "+n(selected.filter(r=>r.d5===r.actual).length)+" 次"));
    $("next").onclick(); assert.equal($("position").value,max?"1":"0");
    $("back").onclick(); assert.equal($("position").value,"0");
    const positions=mode==="all"?selected.keys():[0,Math.floor(max/2),max];
    for (const pos of positions) {
      const r=selected[pos];
      $("position").value=String(pos);
      $("position").oninput();
      assert.equal($("then-one").textContent,+r.d1===1?"看涨":"看跌");
      assert.equal($("then-five").textContent,+r.d5===1?"看涨":"看跌");
      assert.equal($("then-move").textContent,["跌","平价","涨"][+r.actual+1]);
      assert.equal($("then-prices").textContent,price(r.start)+" → "+price(r.end));
      assert.equal($("callout").textContent.includes("精选"),enabled && subset.pick(r));
      assert.equal($("callout").textContent.includes("改错"),subset.broken(r));
      assert.equal($("callout").textContent.includes("改对"),subset.fixed(r));
      const utc=t=>new Date(t).toISOString().slice(5,16).replace("T"," ");
      if(forward) {
        const signed=t=>new Date(+t).toISOString().slice(5,23).replace("T"," ");
        assert.equal($("time").textContent,"签发 "+signed(r.issued)+" → 成交 "+signed(r.end_t)+" UTC");
        assert.equal($("callout").textContent.includes("首次到期前"),r.early==="True");
      } else assert.equal($("time").textContent,utc(+r.t)+" → "+utc(+r.t+60000*r.h)+" UTC");
      if(mode==="all") records++;
    }
    assert.equal($("next").disabled,true);
  }
}
for (const venue of ["bn","okx"]) {
  const path="./results/"+venue+"/";
  const rows=csv(path+"summary.csv"), agrees=csv(path+"agreement.csv");
  const gates=JSON.parse(read(path+"gates.json")).decisions;
  const shifted=venue==="okx"?csv(path+"delay.csv"):[];
  const recent=csv(path+"recent.csv.gz");
  click("venue",venue);
  for (const period of ["recent","archive"]) {
    click("window",period);
    for (const h of ["45","30","60"]) {
      click("h",h);
      const j=["30","45","60"].indexOf(h);
      const one=(source,group)=>source.find(r=>r.h===h && r.period===period && r.group===group);
      const r=one(rows,"all"), c=one(agrees,"agree"), s=one(rows,"separate");
      const thin=one(agrees,"separate_agree");
      assert.ok($("thin-subset").textContent.includes(n(+thin.d5)+"/"+n(+thin.n)));
      assert.equal(primaryModel(venue),gates[j].primary?"D5":"D1");
      assert.equal($("primary").textContent,"看板主判 "+primaryModel(venue));
      assert.equal($("rate1").textContent,percent(+r.d1/+r.n));
      assert.equal($("rate5").textContent,percent(+r.d5/+r.n));
      assert.equal($("change").className,+r.d5>+r.d1?"positive":"negative");
      assert.ok($("difference").textContent.includes((+r.broken).toLocaleString("zh-CN")));
      assert.equal($("controls").children.length,6);
      assert.equal($("controls").children[2].children[2].textContent,percent(+r.fade/+r.n));
      assert.equal($("separate").children[0].children[2].textContent,percent(+s.d5/+s.n));
      assert.equal($("sides").children.length,4);
      assert.equal($("choice").textContent.includes("可标精选"),hasHighlight(venue,j));
      assert.ok($("highlight").innerHTML.includes(percent(+c.d5/+c.n)));
      assert.ok($("highlight").innerHTML.includes(percent(+c.n/+r.n)));
      verifyRemainder(one(agrees,"other"));
      assert.equal($("later").hidden,venue!=="okx");
      assert.equal($("review").hidden,period!=="recent");
      assert.equal($("revisit").hidden,period==="recent");
      const shifts=phases.filter(v=>v.venue===venue&&v.period===period&&v.h===h);
      assert.ok($("shifts").textContent.includes(shifts.filter(v=>+v.delta>0).length+"/"+shifts.length));
      if(period==="recent") verifySelection(recent.filter(r=>r.h===h),hasHighlight(venue,j));
      if (venue==="okx"){
        const z=one(shifted,"all");
        assert.ok($("delayed").textContent.includes(percent(+z.after_d5/+z.n)));
        if (period==="recent" && h==="45") assert.match($("delay-subset").textContent,/52.79%.*不及/);
      }
      checked++;
    }
  }
}
$("revisit").onclick();
assert.ok($("filter").focused&&!$("review").hidden);
assert.equal(records,18936);
const packetPath=process.argv[3]?resolve(process.argv[3]):new URL("./results/forward",import.meta.url).pathname;
if(existsSync(packetPath+"/summary.json")) {
  const stats=JSON.parse(readFileSync(packetPath+"/summary.json","utf8"));
  const recordsTable=csv(packetPath+"/comparison.csv").filter(v=>v.status==="verified");
  assert.equal($("signed").hidden,false);
  assert.equal($("preview").hidden,false);
  click("window","forward");
  for (const h of ["30","45","60"]) {
    click("h",h);
    assert.equal($("forward-info").hidden,false);
    assert.equal($("later").hidden,true);
    assert.equal($("shifts").hidden,true);
    assert.equal($("rate1").textContent,percent(stats[h].all.reference));
    assert.equal($("rate5").textContent,percent(stats[h].all.rate));
    assert.ok($("published").textContent.includes("漏发 "+stats[h].missed+" 格"));
    assert.ok($("published").textContent.includes("缺测 "+stats[h].missing+" 格"));
    verifyRemainder(stats[h].other);
    const thinned=recordsTable.filter(v=>v.h===h && v.separate==="True" && v.consensus==="True");
    const right=thinned.filter(v=>v.d1_hit==="True").length;
    assert.ok($("thin-subset").textContent.includes(thinned.length?right+"/"+thinned.length:"没有两版同向"));
    verifySelection(recordsTable.filter(r=>r.h===h),h!=="60",true);
    checked++;
  }
  assert.equal(records,18936+recordsTable.length);
  click("venue","bn");
  assert.ok($("signed").disabled && $("signed").hidden && $("forward-info").hidden);
  assert.equal($("long")["aria-pressed"],"true");
  assert.ok($("review").hidden);
} else assert.equal($("signed").hidden,true);
console.log("PASS",checked,"report views and",records,"examples matched directions, outcomes, coverage and prices");
