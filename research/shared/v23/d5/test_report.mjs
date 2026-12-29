// Exercise every combination in the embedded report without network or external frameworks.
import {strict as assert} from "node:assert";
import {readFileSync} from "node:fs";
import vm from "node:vm";
import {hasHighlight,primaryModel} from "../supervised/live/d5.mjs";

const read = path => readFileSync(new URL(path,import.meta.url),"utf8");
const html = process.argv[2]?readFileSync(process.argv[2],"utf8"):read("./V23-D5.html");
assert.ok(!html.includes("/*TABLES*/"));
function node() {
  return {style:{},children:[],textContent:"",innerHTML:"",dataset:{},
    append(x){this.children.push(x)},replaceChildren(){this.children=[]},
    setAttribute(k,v){this[k]=v}};
}
const ids = Array.from(html.matchAll(/\bid="([^"]+)"/g),m=>m[1]);
const elements = new Map(ids.map(k=>[k,node()]));
assert.equal(elements.size,ids.length);
const $ = key=>{assert.ok(elements.has(key),key);return elements.get(key)};
const buttons=Array.from(html.matchAll(/<button data-(\w+)="([^"]+)" aria-pressed="(\w+)"/g),
  ([,k,v,pressed])=>({...node(),dataset:{[k]:v},"aria-pressed":pressed}));
assert.equal(buttons.length,7);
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
  const [header,...rows]=read(path).trim().split(/\r?\n/);
  return rows.map(line=>Object.fromEntries(line.split(",").map((v,i)=>[header.split(",")[i],v])));
}
const percent=n=>(100*n).toFixed(2)+"%";
let checked=0;
for (const venue of ["bn","okx"]) {
  const path="./results/"+venue+"/";
  const rows=csv(path+"summary.csv"), agrees=csv(path+"agreement.csv");
  const gates=JSON.parse(read(path+"gates.json")).decisions;
  const shifted=venue==="okx"?csv(path+"delay.csv"):[];
  click("venue",venue);
  for (const period of ["recent","archive"]) {
    click("window",period);
    for (const h of ["45","30","60"]) {
      click("h",h);
      const j=["30","45","60"].indexOf(h);
      const one=(source,group)=>source.find(r=>r.h===h && r.period===period && r.group===group);
      const r=one(rows,"all"), c=one(agrees,"agree"), s=one(rows,"separate");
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
      assert.equal($("later").hidden,venue!=="okx");
      if (venue==="okx"){
        const z=one(shifted,"all");
        assert.ok($("delayed").textContent.includes(percent(+z.after_d5/+z.n)));
        if (period==="recent" && h==="45") assert.match($("delay-subset").textContent,/52.79%.*不及/);
      }
      checked++;
    }
  }
}
console.log("PASS",checked,"report views matched paired counts, highlights, coverage and delay sensitivity");
