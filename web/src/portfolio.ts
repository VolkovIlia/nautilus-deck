type Amount = { units?: number | string; nano?: number; currency?: string }

export function portfolioNumber(value?: Amount | null): number | null {
  if (!value || (value.units == null && value.nano == null)) return null
  const units = String(value.units ?? 0)
  const nano = value.nano ?? 0
  if (Number(units) * nano < 0) return null
  if (!/^-?\d+$/.test(units) || !Number.isInteger(nano) || Math.abs(nano) >= 1e9) return null
  const result = Number(units) + nano / 1e9
  return Number.isFinite(result) ? result : null
}

export function positionRow(p: {
  ticker?: string
  figi?: string
  instrumentUid?: string
  instrumentType?: string
  quantity?: Amount
  averagePositionPrice?: Amount
  currentPrice?: Amount
}) {
  const average = p.averagePositionPrice
  const current = p.currentPrice
  const currency = String(current?.currency || '').toUpperCase()
  return [
    p.ticker || p.figi || p.instrumentUid || '—',
    p.instrumentType || '',
    portfolioNumber(p.quantity),
    portfolioNumber(average),
    portfolioNumber(current),
    '#326e83',
    currency && currency === String(average?.currency || '').toUpperCase() ? currency : null,
  ]
}

export function positionResult(row: any[]): number | null {
  const [, , quantity, average, current, , currency] = row
  if (currency === null || quantity == null || average == null || current == null) return null
  return (current - average) * quantity
}

export function cashRows(rows: unknown, format: (amount: number) => string) {
  if (!Array.isArray(rows) || !rows.length) return '—'
  return rows
    .map((row) => {
      const value = portfolioNumber(row)
      if (value == null || typeof row?.currency !== 'string' || !row.currency) return '—'
      return format(value) + ' ' + row.currency.toUpperCase()
    })
    .join(' · ')
}
