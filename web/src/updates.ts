const catalog = ['audit', 'catalogs', 'plugins', 'strategies', 'adapters']
const versions = /^[a-f0-9]{32}\.[a-f0-9]{32}\.[a-f0-9]{32}$/

// The only base is the last snapshot actually displayed in this tab.
export function restoreSnapshot(next: any, previous: any) {
  if (!next || !Array.isArray(next.runs)) return null
  if (!next._versions)
    return next.runs.some((run: any) => run._reuse) || catalog.some((k) => !Object.hasOwn(next, k))
      ? null
      : next
  if (!versions.test(next._versions)) return null
  const current = next._versions.split('.')
  const base = previous?._versions?.split('.') || []
  const byId = new Map<string, any>((previous?.runs || []).map((run: any) => [run.id, run]))
  for (const field of catalog) {
    if (Object.hasOwn(next, field)) continue
    if (base[0] !== current[0] || !Object.hasOwn(previous, field)) return null
    next[field] = previous[field]
  }
  for (const [index, run] of next.runs.entries()) {
    if (!run._reuse) continue
    const saved = byId.get(run.id)
    if (!saved) return null
    if (run._reuse === 'history' && base[1] === current[1]) {
      next.runs[index] = saved
    } else if (run._reuse === 'orders' && base[2] === current[2] && Array.isArray(saved.order_log)) {
      run.order_log = saved.order_log
      delete run._reuse
    } else return null
  }
  return next
}
