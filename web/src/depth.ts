function priceKey(raw: unknown) {
  const match = /^(\d+)(?:\.(\d{1,9}))?$/.exec(String(raw))
  return match && BigInt(match[1]) + '.' + (match[2] || '').padEnd(9, '0')
}

export function matchLevels(
  book: any,
  nodes: any[],
  symbol: string,
  connection: string,
  account: string,
  mode: string,
) {
  const sides = ['bids', 'asks'] as const
  const orders = []
  if (account && ['Sandbox', 'Live'].includes(mode)) {
    for (const node of nodes) {
      if (
        node.mode !== mode ||
        node.connection !== connection ||
        node.account !== account ||
        node.strategy?.symbol !== symbol ||
        (node.venue || 'MOEX') !== 'MOEX'
      )
        continue
      for (const order of node.order_log || []) {
        if (order.closed || !['BUY', 'SELL'].includes(order.side)) continue
        const side = order.side === 'BUY' ? 'bids' : 'asks'
        const price = priceKey(order.price)
        const level =
          book.consistent && price ? book[side].findIndex((l: any) => priceKey(l.decimal) === price) : -1
        orders.push({ node, order, side, level })
      }
    }
  }
  const max = Math.max(1, ...sides.flatMap((s) => book[s].map((l: any) => Number(l.quantity))))
  const rows = Array.from({ length: Math.max(book.asks.length, book.bids.length) }, (_, index) =>
    sides.map((side) => ({
      level: book[side][index],
      width: (100 * Number(book[side][index]?.quantity || 0)) / max,
      highlight: orders.some((o) => o.side === side && o.level === index),
      side,
    })),
  )
  return { rows, orders }
}

// A stable primitive avoids recreating price lines on each node heartbeat.
export function priceLines(orders: ReturnType<typeof matchLevels>['orders']) {
  const values = new Map<string, { side: string; price: string; count: number }>()
  for (const { node, order } of orders) {
    const price = priceKey(order.price)
    if (!price || Number(price) <= 0 || node.phase === 'stale') continue
    const key = order.side + price
    const row = values.get(key)
    if (row) row.count++
    else
      values.set(key, { side: order.side, price: price.replace(/0+$/, '').replace(/\.$/, ''), count: 1 })
  }
  return JSON.stringify([...values.values()])
}
