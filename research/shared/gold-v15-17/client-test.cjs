// Run the bundled script against in-memory controls. This tests state, not layout.
const fs=require('node:fs'),vm=require('node:vm'),os=require('node:os'),path=require('node:path')
const {execFileSync}=require('node:child_process')
const test=require('node:test'),assert=require('node:assert/strict')
const fixture=require('./archive.json')
const tmp=fs.mkdtempSync(path.join(os.tmpdir(),'xau-build-'))
let html
try{
  execFileSync(process.execPath,[path.join(__dirname,'build.cjs'),tmp])
  html=fs.readFileSync(path.join(tmp,'XAUUSD.html'),'utf8')
}finally{fs.rmSync(tmp,{recursive:true,force:true})}
function control(id){
  return {children:[],dataset:{},clientWidth:330,clientHeight:168,
    setAttribute(k,v){this[k]=v},querySelectorAll(){return []},
    append(...args){this.children.push(...args)},replaceChildren(){this.children=[]},
    set innerHTML(v){
      this.valueHTML=v
      if(id==='models')this.children=Array.from(v.matchAll(/<button>/g),()=>control())
    },get innerHTML(){return this.valueHTML}
  }
}
function start(protocol,data=fixture){
  const ui=Object.fromEntries(Array.from(html.matchAll(/ id="([^"]+)"/g),([,id])=>[id,control(id)]))
  for(const id of ['range','horizon','basis']){
    const group=html.split('id="'+id+'"')[1].split('</div>')[0]
    ui[id].children=Array.from(group.matchAll(/data-v="([^"]+)"/g),([,v])=>({...control(),dataset:{v}}))
  }
  const env={location:{protocol},document:{getElementById:id=>ui[id],addEventListener(){},createElement:()=>control()},
    window:{addEventListener(){}},ResizeObserver:class{observe(){}},setTimeout(){},setInterval(){},clearTimeout(){},
    localStorage:{getItem(){},setItem(){}},AbortSignal,
    Date:class extends Date{static now(){return data.at}},
    fetch:async url=>{assert.equal(url,'/market');return {ok:true,json:async()=>data}}}
  vm.runInNewContext(html.split('<script>')[1].split('</script>')[0],env)
  return {ui,env}
}
test('file opens in replay, switches models, seeks and reads held-out results',()=>{
  const {ui}=start('file:')
  assert.equal(ui.status.textContent,'历史回放')
  assert.equal(ui.models.children.length,3)
  assert.match(ui.chart.innerHTML,/linearGradient/)
  ui.models.children[1].onclick()
  assert.match(ui.detail.innerHTML,/V16/)
  const last=ui.seek.value
  ui.before.onclick()
  assert(ui.seek.value<last)
  ui.end.onclick()
  assert.equal(ui.seek.value,last)
  ui.basis.children[2].onclick()
  ui.horizon.children[2].onclick()
  assert.match(ui.scores.innerHTML,/158 \/ 329/)
  assert.match(ui.scores.innerHTML,/117 \/ 260/)
})
test('live data loads without login, then stale quotes and source failures hide the signal',async()=>{
  const {ui,env}=start('https:')
  await new Promise(resolve=>setImmediate(resolve))
  assert.equal(ui.status.textContent,'已核验收盘')
  assert.equal(ui.price.textContent,'3,670.73')
  assert.equal(ui.models.children.length,3)
  ui.past.onclick()
  assert.equal(ui.status.textContent,'历史回放')
  env.Date=class extends Date{static now(){return fixture.at+300000}}
  env.fetch=async()=>({ok:true,json:async()=>({...fixture,at:env.Date.now()})})
  await ui.live.onclick()
  assert.match(ui.warning.textContent,/休市或报价延迟/)
  assert(!ui.main.hidden)
  assert.match(ui.quoteTitle.textContent,/非当前报价/)
  assert.equal(ui.models.innerHTML.match(/暂停/g).length,3)
  assert.doesNotMatch(ui.models.innerHTML,/data-s=/)
  env.fetch=async()=>({ok:false})
  await ui.refresh.onclick()
  assert.match(ui.warning.textContent,/行情源暂时不可用/)
  assert.equal(ui.price.textContent,'3,670.73')
  assert.equal(ui.status.textContent,'暂停判断')
  ui.past.onclick()
  assert(!ui.main.hidden)
  assert.equal(ui.models.children.length,3)
  assert.match(ui.quoteTitle.textContent,/回放/)
})
