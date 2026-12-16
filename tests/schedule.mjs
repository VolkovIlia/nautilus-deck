import assert from 'node:assert/strict'
import {canPrice, projectFeed, remainingTime, waitingForStart} from '../web/src/feed.ts'

const node = {
  phase:'paused',mode:'Sandbox',startup:'scheduled',remaining_ms:62000,
  feed:{state:'scheduled'}
}
assert.equal(remainingTime(0,'d'),'00:00:00')
assert.equal(remainingTime(1,'d'),'00:00:01')
assert.equal(remainingTime(86400000+3661000,'дн.'),'1 дн. 01:01:01')
assert.equal(remainingTime(projectFeed(node,2400,true).countdownMs,'d'),'00:01:00')
assert.equal(projectFeed(node,8000,true).countdownMs,null)
assert.equal(projectFeed(node,500,false).countdownMs,null)
// A local countdown reaching zero cannot grant permission to trade.
assert.equal(waitingForStart(projectFeed({...node,remaining_ms:200},1000,true)),true)
const ready={...node,bid:'300',ask:'301',feed:{state:'fresh',age_ms:1,max_age_ms:15000},remaining_ms:0}
for(const startup of ['scheduled','checking']) {
  assert.equal(canPrice({...ready,startup},'sell',false),false)
}
assert.equal(canPrice({...ready,startup:'matched'},'sell',false),true)
assert.equal(waitingForStart({...node,mode:'Live',startup:'interrupted'}),true)
console.log('PASS server countdown, offline display and scheduled trading controls')
