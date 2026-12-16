// Fixed-point products for share orders. Do not mix venue currencies or
// compute a cash effect from provisional or missing commissions.
const scale = 10n ** 18n
function parseDecimal(input: unknown) {
  const match = /^(-?)([0-9]{1,32})(?:\.([0-9]{1,18}))?$/.exec(String(input))
  if (!match) return null
  return BigInt(match[1] + match[2] + (match[3] || '').padEnd(18, '0'))
}
function money(n: bigint) {
  const absolute = n < 0n ? -n : n
  return (
    (n < 0n ? '-' : '') +
    String(absolute / scale) +
    '.' +
    String(absolute % scale)
      .padStart(18, '0')
      .replace(/0+$/, '')
      .padEnd(2, '0')
  )
}
type EventRow = {
  ns: string
  kind: string
  last_qty?: string | number
  last_px?: string | number
  commission?: string
  currency?: string
  trade_id?: string
  venue_order_id?: string
  journal_fee?: { state: string; amount?: string | null }
}
type Order = { side: string; filled: string | number; events: EventRow[] }

export function executions(order: Order, currency: string, broker: boolean) {
  let gross = 0n,
    fees = 0n,
    quantity = 0n
  let reliable = true,
    known = true,
    provisional = false,
    conflict = false
  const ids = new Set<string>()
  const rows = order.events
    .filter((e) => e.kind === 'OrderFilled')
    .map((e) => {
      const qty = parseDecimal(e.last_qty),
        px = parseDecimal(e.last_px)
      if (e.trade_id) {
        if (ids.has(e.trade_id)) reliable = false
        ids.add(e.trade_id)
      }
      if (
        qty == null ||
        px == null ||
        qty <= 0n ||
        qty % scale !== 0n ||
        px <= 0n ||
        (e.currency && e.currency !== currency)
      )
        reliable = false
      else {
        gross += (qty / scale) * px
        quantity += qty
      }
      const journal = broker ? e.journal_fee : null
      const state = journal?.state || (broker ? 'engine' : 'simulation')
      const raw = journal ? journal.amount : e.commission
      const [value, unit, extra] = (raw || '').trim().split(/\s+/)
      const fee = parseDecimal(value)
      if (state === 'conflict') conflict = true
      if (state === 'provisional') provisional = true
      if (
        fee === null ||
        extra ||
        unit !== currency ||
        !['final', 'provisional', 'simulation', 'engine'].includes(state)
      )
        known = false
      else fees += fee
      return { event: e, state, raw }
    })
  reliable &&=
    rows.length > 0 && quantity === parseDecimal(order.filled) && ['BUY', 'SELL'].includes(order.side)
  const observed = rows.some((r) => r.state === 'engine')
  const complete = reliable && known && !conflict
  return {
    rows,
    reliable,
    conflict,
    observed,
    provisional,
    gross: reliable ? money(gross) : null,
    fees: complete ? money(fees) : null,
    cash:
      complete && !observed && !provisional
        ? money((order.side === 'BUY' ? -gross : gross) - fees)
        : null,
  }
}

// Amount at the entered limit. A replacement applies to the unfilled shares only.
export function tradePreview(run: any, op: string, id: string, qty: number, price: string) {
  const replacing = op === 'replace'
  const original = replacing ? run.order_log?.find((o: any) => o.id === id && !o.closed) : null
  const side = replacing ? original?.side : op === 'buy' ? 'BUY' : 'SELL'
  const units = Number(run.units)
  const amount = Number(replacing ? original?.remaining : op === 'close' ? units : qty)
  const lot = Number(run.lot_size)
  const value = price.trim().replace(',', '.')
  const px = /^[0-9]{1,9}(\.[0-9]{1,8})?$/.test(value) ? parseDecimal(value) : null
  const step = parseDecimal(run.price_step)
  const valid = Number.isSafeInteger(amount) && amount > 0 && amount <= 1e7
  const gross = valid && px && px > 0n ? BigInt(amount) * px : null
  const after =
    valid && run.units != null && Number.isSafeInteger(units) && !replacing
      ? units + (side === 'BUY' ? amount : -amount)
      : null
  let error = ''
  if (replacing && !original) error = 'Заявка уже не активна'
  else if (!replacing && run.orders?.length) error = 'Уже есть активная заявка'
  else if (!valid) error = 'Укажите положительное целое количество бумаг.'
  else if (lot > 0 && amount % lot !== 0) error = 'Количество должно быть кратно лоту'
  else if (!gross) error = 'Укажите цену'
  else if (px && step && px % step !== 0n) error = 'Цена должна быть кратна шагу инструмента'
  else if (!replacing && amount > run.risk?.order) error = 'Превышен лимит одной заявки.'
  else if (after !== null && after < 0) error = 'Недостаточно бумаг в позиции робота.'
  else if (after !== null && side === 'BUY' && after > run.risk?.position)
    error = 'Превышен лимит позиции.'
  return {
    value,
    amount: valid ? amount : null,
    side,
    gross: gross ? money(gross) : null,
    after,
    lot: lot > 0 ? lot : null,
    error,
  }
}
