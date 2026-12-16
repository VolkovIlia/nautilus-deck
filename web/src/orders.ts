import { wave } from './data'
export const stages: Record<string, string> = {
  OrderInitialized: 'Робот создал заявку',
  OrderSubmitted: 'Отправлена',
  OrderAccepted: 'Принята',
  OrderFilled: 'Исполнение',
  OrderPendingCancel: 'Запрошена отмена',
  OrderCanceled: 'Отменена',
  OrderRejected: 'Отклонена',
  OrderDenied: 'Запрещена',
  OrderUpdated: 'Изменена',
  OrderPendingUpdate: 'Запрошено изменение',
  OrderExpired: 'Истёк срок',
}
export const statuses: Record<string, string> = {
  INITIALIZED: 'Создана',
  ACCEPTED: 'В рынке',
  SUBMITTED: 'Отправлена',
  PARTIALLY_FILLED: 'Частично исполнена',
  FILLED: 'Исполнена',
  CANCELED: 'Отменена',
  EXPIRED: 'Истёк срок',
  REJECTED: 'Отклонена',
  DENIED: 'Запрещена',
  PENDING_CANCEL: 'Отмена',
  PENDING_UPDATE: 'Изменение',
}
const ns = (s: number) => String(s) + '000000000'
export function scenarios() {
  const end = Date.parse('2026-08-03T11:32:00Z') / 1000
  const runs = [
    ['EMA Trend', 'SBER', 'BUY', 315.4, 100, 40, 315.82, 'PARTIALLY_FILLED'],
    ['Donchian', 'GAZP', 'SELL', 128.1, 200, 0, 127.2, 'ACCEPTED'],
    ['RSI Reversal', 'LKOH', 'BUY', 6460, 10, 10, 6481, 'FILLED'],
    ['EMA Trend', 'SBER', 'SELL', 316.78, 50, 0, 315.82, 'CANCELED'],
  ].map(([name, symbol, side, price, qty, filled, last, status]: any, i) => {
    const start = end - 60 * [23, 28, 41, 38][i] + 7
    const events: any[] = [
      { kind: 'OrderInitialized', ns: ns(start) },
      { kind: 'OrderSubmitted', ns: ns(start + 1) },
      { kind: 'OrderAccepted', ns: ns(start + 2) },
    ]
    if (filled) {
      if (i === 0)
        events.push({
          kind: 'OrderFilled',
          ns: ns(end - 14 * 60 + 9),
          last_qty: 10,
          last_px: '315.40',
          commission: '1.58 RUB',
          trade_id: 'DEMO-101',
        })
      events.push({
        kind: 'OrderFilled',
        ns: ns(end - 12 * 60 + 17),
        last_qty: i === 0 ? 30 : filled,
        last_px: price.toFixed(2),
        commission: i === 0 ? '4.73 RUB' : '32.30 RUB',
        trade_id: 'DEMO-' + (102 + i),
      })
    }
    if (status === 'CANCELED') events.push({ kind: 'OrderCanceled', ns: ns(start + 315) })
    const closePath = [
      316.35, 316.19, 316.56, 316.38, 316.05, 316.29, 316.55, 316.39, 316.1, 315.89, 316.04, 315.91,
      315.56, 315.4, 315.69, 315.62, 315.89, 315.82,
    ]
    const candles = wave(818 + i, 69).map((v, j, arr) => {
      const anchor = (k: number) => {
        const a = Math.floor(k / 4)
        return closePath[a] + (((closePath[a + 1] || closePath[a]) - closePath[a]) * (k % 4)) / 4
      }
      const scale = i === 2 ? 60 : 1
      const val = (k: number) =>
        +(last + scale * (anchor(k) - 315.82 + (k % 4 ? Math.sin(k * 17) * 0.062 : 0))).toFixed(2)
      const o = val(Math.max(0, j - 1)),
        c = val(j)
      return [
        end - 60 * (68 - j),
        o,
        Math.max(o, c) + scale * (0.02 + Math.abs(Math.cos(j)) * 0.04),
        Math.min(o, c) - scale * (0.02 + Math.abs(Math.sin(j)) * 0.04),
        c,
      ]
    })
    return {
      id: 'demo' + i,
      phase: 'running',
      mode: 'DEMO',
      strategy: { name, symbol },
      candles,
      order_log: [
        {
          id: 'D-' + (1748 - i),
          venue_id: 'SIM-' + (1748 - i),
          side,
          qty,
          filled,
          remaining: qty - filled,
          price,
          avg: filled ? price : null,
          status,
          created: ns(start),
          updated: events.at(-1).ns,
          closed: i > 1,
          events,
          origin: 'robot',
        },
      ],
    }
  })

  // One instrument, one node, several independent client IDs.
  const sell = end - 32 * 60 + 12
  runs[0].order_log.push(...runs[3].order_log, {
    id: 'D-1744',
    venue_id: 'SIM-1744',
    side: 'SELL',
    qty: 50,
    remaining: 50,
    filled: 0,
    price: 316.25,
    avg: null,
    status: 'ACCEPTED',
    closed: false,
    origin: 'robot',
    created: ns(sell),
    updated: ns(sell + 200),
    events: [
      { kind: 'OrderInitialized', ns: ns(sell), price: '316.66' },
      { kind: 'OrderSubmitted', ns: ns(sell + 1) },
      { kind: 'OrderAccepted', ns: ns(sell + 2) },
      { kind: 'OrderPendingUpdate', ns: ns(sell + 199) },
      { kind: 'OrderUpdated', ns: ns(sell + 200), price: '316.25' },
    ],
  })
  return runs.slice(0, 3)
}
