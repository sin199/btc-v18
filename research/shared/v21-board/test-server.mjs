import {test} from 'node:test'
import assert from 'node:assert/strict'
import {readFileSync} from 'node:fs'
import {makeServer} from './server.mjs'
import {readMarket} from './public/market.mjs'

const feed=JSON.parse(readFileSync(new URL('./public/snapshot.json',import.meta.url)))
const unavailable=async()=>{throw Error('offline')}
const request=new Request('https://example.org/api/market')
test('One whole feed at a time. No prior snapshot on server failure.',async()=>{
  let calls=0,now=feed.asOf
  const server=makeServer({},async()=>{calls++;return calls===1?feed:unavailable()},()=>now)
  const fallback=()=>server.fetch(request)
  const [a,b]=await Promise.all([readMarket(unavailable,fallback,()=>now),fallback()])
  assert.equal(calls,1)
  assert.equal(b.status,200)
  assert.equal(a.via,'站内')
  assert.equal(a.decisions.length,60)
  assert.deepEqual(a.data,feed)
  now+=35000
  assert.equal((await fallback()).status,503)
  await assert.rejects(readMarket(unavailable,fallback,()=>now))
})

test('Worker requests use manual redirects and never follow a location from the exchange',async t=>{
  const calls=[],log=[]
  t.mock.method(console,'warn',(...items)=>log.push(items.join(' ')))
  t.mock.method(globalThis,'fetch',async (url,opts)=>{
    calls.push({url,opts})
    return new Response(null,{status:302,headers:{Location:'https://example.org/other'}})
  })
  const server=makeServer({})
  for(const path of ['/api/market','/api/legacy']){
    const res=await server.fetch(new Request('https://example.org'+path+'?client=visitor'))
    assert.equal(res.status,503)
    assert.deepEqual(await res.json(),{error:'行情不可用'})
  }
  assert.equal(calls.length,3)
  for(const {url,opts} of calls){
    assert.ok(['fapi.binance.com','api.bybit.com'].includes(new URL(url).hostname))
    assert.equal(opts.redirect,'manual')
    assert.equal(opts.signal instanceof AbortSignal,true)
  }
  assert.match(log.join(' '),/HTTP 302/)
  assert.doesNotMatch(JSON.stringify([log,calls]),/visitor|example\.org/)
})
test('Stale and discontinuous fallback never enable signals',async()=>{
  const data=structuredClone(feed)
  const get=()=>Promise.resolve(Response.json(data))
  await assert.rejects(readMarket(unavailable,get,()=>data.asOf+31000))
  data.by.recent[1][0]=0
  await assert.rejects(readMarket(unavailable,get,()=>data.asOf))
  assert.equal((await readMarket(async()=>feed,unavailable)).via,'浏览器')
})
test('Only declared read-only routes, no arbitrary URL forwarding',async()=>{
  const server=makeServer({'/index.html':['text/html','ok']},unavailable)
  for(const [path,status] of [['/',200],['/api/proxy',404],['/constructor',404],['/.openai/hosting.json',404]]){
    assert.equal((await server.fetch(new Request('https://example.org'+path))).status,status)
  }
  assert.equal((await server.fetch(new Request(request,{method:'POST'}))).status,405)
})
