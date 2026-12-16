type Translate = (s: string) => string
const reasons: Record<string, string> = {
  submitted: 'Робот отправил заявку',
  cancel: 'Робот запросил отмену',
  working: 'Уже есть активная заявка',
  balance: 'Нет данных о свободном остатке',
  risk: 'Лимит риска остановил вход',
  flat: 'Нет позиции для закрытия',
  holding: 'Робот удерживает позицию',
  size: 'После расчёта по бюджету и объёму свечи не хватает на лот',
  wait: 'Ожидание сигнала',
  paused: 'Торговля приостановлена',
  expired: 'Срок профиля истёк',
  supervision: 'Потеряна связь с API',
  quote: 'Котировка устарела',
  lot: 'Лимит заявки меньше лота',
}
export function reason(r: any, t: Translate) {
  return t(reasons[r.reason] || 'Причина не записана')
}
export function signal(r: any, t: Translate) {
  if (r.halted) return t('Лимит риска')
  if (r.effective_exit && !r.exit) return t('Выход по расписанию')
  if (r.effective_exit) return t('Сигнал выхода')
  return t(r.enter ? 'Сигнал входа' : 'Ожидание сигнала')
}
export function submitted(r: any, t: Translate) {
  return t(r.side === 'BUY' ? 'Покупка' : 'Продажа') + ' × ' + r.qty
}
export function linkedOrder(run: any, r: any) {
  if (r?.reason !== 'submitted' || !r.ns || !r.order) return
  return run?.order_log?.find(
    (o: any) => o.id === r.order && o.origin === 'robot' && o.decision?.ns === r.ns,
  )
}
