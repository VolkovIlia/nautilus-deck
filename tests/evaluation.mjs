import assert from 'node:assert/strict'
import { linkedOrder, signal } from '../web/src/evaluation.ts'

const item = {reason:'submitted', order:'same', ns:'1888888888888888881'}
const order = {id:item.order, origin:'robot', decision:{ns:item.ns}}
const run = {order_log:[order]}
assert.equal(linkedOrder(run,item),order)
assert.equal(linkedOrder(run,{...item, ns:'1888888888888888882'}),undefined)
assert.equal(linkedOrder(run,{...item, reason:'cancel'}),undefined)
assert.equal(linkedOrder({order_log:[{...order,origin:'manual'}]},item),undefined)
assert.equal(linkedOrder({},item),undefined)
assert.equal(signal({enter:true,effective_exit:true,exit:false},s=>s),'Выход по расписанию')
