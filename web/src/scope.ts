type Translate = (key: string) => string
export function accountScope(key: any, account: string) {
  if (!account || key?.adapter !== 'tbank') return ''
  const mode = key.env === 'production' ? 'Live' : key.env === 'sandbox' ? 'Sandbox' : ''
  return mode ? mode + ':' + account : ''
}
export function runAccount(run: any) {
  return ['Sandbox', 'Live'].includes(run?.mode) && run.account ? run.mode + ':' + run.account : ''
}
export function executionLabel(run: any, t: Translate) {
  return runAccount(run)
    ? run.mode + ' · ' + run.account
    : run.mode === 'Training'
      ? t('Тренажёр')
      : ['Paper', 'Shadow'].includes(run.mode)
        ? run.mode + ' · ' + t('Локальное исполнение')
        : run.mode
}
export function robotLabel(run: any) {
  return run.strategy.name + ' · v' + run.strategy.version + ' · ' + run.strategy.symbol
}
export function selectedRuns(runs: any[], scope: string, currentAccount: string) {
  if (scope === 'all') return runs
  if (scope.startsWith('run:')) return runs.filter((r) => 'run:' + r.id === scope)
  return scope && scope === currentAccount ? runs.filter((r) => runAccount(r) === scope) : []
}

// The worker publishes most recently updated orders first, retaining all open orders.
export function orderHighlight(run: any) {
  const orders = run.order_log || []
  const active = orders.filter((o: any) => !o.closed)
  const order = active.find((o: any) => o.origin === 'robot') || active[0] || orders[0]
  return { order, active: active.length }
}
