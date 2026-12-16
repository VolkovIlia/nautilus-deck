import assert from 'node:assert/strict'
import { chartLevels } from '../web/src/orderLevels.ts'

const ns = s => String(s * 1e9)
const focus = {
  id: 'a', created: ns(5), updated: ns(34), price: '101', closed: false, side: 'BUY',
  events: [
    {kind:'OrderInitialized',ns:ns(5),price:'100'},
    {kind:'OrderPendingUpdate',ns:ns(13),price:'120'},
    {kind:'OrderFilled',ns:ns(16),last_px:'99'},
    {kind:'OrderUpdated',ns:ns(18),price:'101'},
    {kind:'OrderFilled',ns:ns(34),last_px:'100.5'}
  ]
}
const closed = { ...focus,id:'b',closed:true,side:'SELL',status:'CANCELED',updated:ns(22),events:[] }
const others = [focus,closed,{...closed,id:'before',updated:ns(9)},{...closed,id:'after',created:ns(30),updated:ns(40)}]
const chart = chartLevels(focus,others,10,30,false)
assert.equal(chart.total,2)
assert.deepEqual(chart.values,[100,101,99,101])
assert.deepEqual(chart.levels[0].segments.map(x=>[x.at,x.until]),[[5,18],[18,30]])
assert.equal(chart.levels[0].fills.length,1)
assert.equal(chart.levels[1].segments[0].until,22)
assert.equal(chart.levels[1].fills.length,0)
const single = chartLevels(focus,others,20,35,true)
assert.deepEqual(single.values,[101,100.5])
assert.equal(single.total,3)
const busy = chartLevels(focus,[...Array.from({length:24},(_,i)=>({...closed,id:String(i)})),{...focus,id:'active'}],10,30,false)
assert.equal(busy.total,26)
assert.equal(busy.levels.length,8)
assert.equal(busy.levels[1].o.id,'active')
console.log('PASS order overlays, replacement events, fills and chart boundaries')
