// Use elapsed time since requesting the server snapshot so the owner's clock
// need not agree with the host's. The native worker rechecks every command.
export function projectFeed(run: any, elapsed: number, online: boolean) {
  const feed = run.feed
  if (!['running', 'paused', 'starting', 'stale'].includes(run.phase)) return run
  let state = feed?.state || 'unknown'
  const age = feed?.age_ms == null ? null : feed.age_ms + elapsed
  if (!online || elapsed >= 8000 || run.phase === 'stale') state = 'unknown'
  else if (run.phase === 'starting') state = 'starting'
  else if (state === 'fresh' && (age == null || age > feed.max_age_ms)) state = 'stale'
  return {
    ...run,
    feed: { ...feed, state, age_ms: age },
    countdownMs:
      state !== 'unknown' && run.remaining_ms > 0 ? Math.max(0, run.remaining_ms - elapsed) : null,
    bid: state === 'fresh' ? run.bid : null,
    ask: state === 'fresh' ? run.ask : null,
  }
}
export function canPrice(run: any, op: string, liveEnabled: boolean) {
  return !!(
    run?.feed?.state === 'fresh' &&
    run.bid &&
    run.ask &&
    !waitingForStart(run) &&
    !run.recovery &&
    !run.expired &&
    (run.mode !== 'Live' || (liveEnabled && run.api_online)) &&
    (run.phase === 'running' || (run.phase === 'paused' && ['sell', 'close'].includes(op)))
  )
}

export const startupLabels: Record<string, string> = {
  checking: 'Идёт стартовая сверка',
  matched: 'Стартовая сверка пройдена',
  orders: 'При запуске обнаружены открытые заявки',
  cash: 'При запуске не удалось подтвердить остатки RUB',
  position: 'Позиция при запуске не совпала с данными брокера или предыдущего запуска',
  unavailable: 'Для стартовой сверки недостаточно данных',
  interrupted: 'Стартовая сверка прервана',
  timeout: 'Время стартовой сверки истекло',
  changed: 'Состояние изменилось во время стартовой сверки',
  reviewed: 'Работа возобновлена после сверки',
}

export function waitingForStart(run: any) {
  return (
    run.startup === 'checking' ||
    run.startup === 'scheduled' ||
    (['Sandbox', 'Live'].includes(run.mode) && run.remaining_ms > 0)
  )
}

export function remainingTime(ms: number, day: string) {
  const seconds = Math.max(0, Math.ceil(ms / 1000))
  const days = Math.floor(seconds / 86400)
  const time = [Math.floor(seconds / 3600) % 24, Math.floor(seconds / 60) % 60, seconds % 60]
    .map((n) => String(n).padStart(2, '0'))
    .join(':')
  return (days ? days + ' ' + day + ' ' : '') + time
}
