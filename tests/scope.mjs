import assert from 'node:assert/strict'
import { accountScope, selectedRuns, executionLabel, runAccount } from '../web/src/scope.ts'

const runs = ['Sandbox', 'Live', 'Paper', 'Shadow'].map(mode => ({ mode, id: mode, account: '222' }))
const sandbox = accountScope({ adapter: 'tbank', env: 'sandbox' }, '222')
const live = accountScope({ adapter: 'tbank', env: 'production' }, '222')
assert.deepEqual(selectedRuns(runs, sandbox, sandbox), [runs[0]])
assert.deepEqual(selectedRuns(runs, live, live), [runs[1]])
assert.deepEqual(selectedRuns(runs, sandbox, live), [])
assert.deepEqual(selectedRuns(runs, 'run:Paper', live), [runs[2]])
assert.deepEqual(selectedRuns(runs, 'run:missing', live), [])
assert.deepEqual(selectedRuns(runs, 'all', live), runs)
assert.equal(accountScope({ adapter: 'moex', env: 'production' }, '222'), '')
for (const r of runs.slice(2)) {
  assert.equal(runAccount(r), '')
  assert.equal(executionLabel(r, () => 'Local execution'), r.mode + ' · Local execution')
}

import { orderHighlight } from '../web/src/scope.ts'
const latest = { id:'closed',closed:true,origin:'robot' }
const manual = { id:'manual',closed:false,origin:'manual' }
const first = { id:'first',closed:false,origin:'robot' }
const second = { id:'second',closed:false,origin:'robot' }
assert.deepEqual(orderHighlight({order_log:[latest, manual, first, second]}),{order:first,active:3})
assert.equal(orderHighlight({order_log:[latest,manual]}).order,manual)
assert.equal(orderHighlight({order_log:[latest]}).order,latest)
assert.equal(orderHighlight({}).order,undefined)
