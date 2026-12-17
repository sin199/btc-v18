import vm from 'node:vm';
import worker from '../dist/server/index.js';
import {readFileSync} from 'node:fs';
import {createHash} from 'node:crypto';
import assert from 'node:assert/strict';
const request=(path,method='GET')=>worker.fetch(new Request('https://private.invalid'+path,{method}));
const page=await(await request('/v15')).text();
const original=readFileSync('src/muse-v15.txt');
const sha=b=>createHash('sha256').update(b).digest('hex');
const expected='6effcc279a1028e7bc60deff214bef7f149e56473d4f10bc320d36f28ebf5900';
assert.equal(sha(original),expected);
assert.equal(await(await request('/v15/')).text(),page);
assert.ok((await(await request('/')).text()).includes('href="/v15"'));
assert.ok(page.includes(expected));
assert.equal((await request('/v15','POST')).status,405);
const response=await request('/BTC-V15-Muse.txt');
assert.equal(response.status,200);
assert.equal(response.headers.get('content-disposition'),'attachment; filename="BTC-V15-Muse.txt"');
assert.equal(sha(Buffer.from(await response.arrayBuffer())),expected);
assert.equal((await(await request('/BTC-V14-Muse.txt')).text()),readFileSync('src/muse.txt','utf8'));
const js=new vm.Script(page.split('<script>')[1].split('</script>')[0]);
function mock(mobile){
 const nodes=Object.fromEntries(Array.from(page.matchAll(/<[^>]* id="(\w+)"[^>]*>([^<]*)/g),m=>[m[1],{classList:{toggle(){}},hidden:m[0].includes(' hidden'),textContent:m[2],appendChild(n){this.box=n}}]));
 let data={};
 const navigator={clipboard:{writeText:async text=>{data.copy=text}}};
 if(mobile){
  navigator.canShare=a=>a.files[0] instanceof File;
  navigator.share=async obj=>{data.file=obj.files[0]};
 }
 js.runInNewContext({document:{getElementById:id=>nodes[id],createElement:()=>({setAttribute(){},focus(){},select(){},setSelectionRange(){}}),execCommand:()=>false},navigator,location:{origin:'https://private.invalid'},atob,File,TextDecoder});
 return {nodes,data,navigator}
}
for(const mobile of [true,false]){
 const {nodes,data,navigator}=mock(mobile);
 assert.equal(nodes.share.hidden,!mobile);
 if(mobile){
  await nodes.share.onclick();
  assert.equal(data.file.name,'BTC-V15-Muse.txt');
  assert.equal(data.file.type,'text/plain');
  assert.equal(data.file.size,134410);
  assert.equal(sha(Buffer.from(await data.file.arrayBuffer())),expected);
  navigator.share=async()=>{throw Object.assign(Error('cancel'),{name:'AbortError'})};
  await nodes.share.onclick();assert.ok(nodes.sent.textContent.includes('取消'));
  navigator.share=async()=>{throw Error('unavailable')};
  await nodes.share.onclick();assert(nodes.backup.open);assert(nodes.share.hidden);
 }
 await nodes.copyText.onclick();assert.equal(sha(data.copy),expected);
 await nodes.copyLink.onclick();assert.equal(data.copy,'https://private.invalid/v15');
 await nodes.copyNote.onclick();assert.ok(data.copy.includes('不下单'));
 delete navigator.clipboard;
 await nodes.copyText.onclick();assert.equal(sha(nodes.pasted.box.value),expected);
}
console.log('PASS media attachment, cancel, unsupported platform, raw download, instructions and copy, selection fallback, V14 preserved',expected)
