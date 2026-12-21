import {readFileSync} from 'node:fs'
import {runInNewContext} from 'node:vm'
import assert from 'node:assert/strict'
const html=readFileSync(process.argv[2]+'/V23-training.html','utf8')
const nodes=Object.fromEntries([...html.matchAll(/id="(\w+)"/g)].map(([,id])=>[id,{setAttribute(){}}]))
nodes.filter.value='all'
nodes.direction.value='0'
runInNewContext(html.split('<script>')[1].split('</script>')[0],{document:{getElementById:id=>nodes[id]}})
for(const [id,n,rate] of [['bn',212,'17.0%'],['okx',216,'14.4%']]){
 nodes[id].onclick()
 assert.match(nodes.count.textContent,new RegExp(String(n)))
 assert(nodes.cards.innerHTML.includes(rate))
 for(const side of ['0','1','-1']){
  nodes.direction.value=side
  nodes.direction.onchange()
  for(const pick of ['all','no','joint','miss']){
   nodes.filter.value=pick
   nodes.filter.onchange()
   for(let j=0;j<15&&!nodes.more.hidden;j++)nodes.more.onclick()
   assert(nodes.more.hidden)
   for(const item of [nodes.rows,nodes.cards,nodes.period]){
    assert(!/undefined|NaN|null|Infinity/.test(item.innerHTML))
   }
   assert.equal(nodes.rows.innerHTML.split('<details>').length-1,Number(nodes.count.textContent.split(' ')[1]))
  }
 }
 nodes.filter.value='all'
 nodes.direction.value='0'
}
console.log('PASS report data binding across 24 filter combinations')
