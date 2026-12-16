// Inputs are restricted by the caller to one node and the current journal filter.
type Event = { kind: string; ns: string; price?: string; last_px?: string }
type Order = {
  id: string
  created: string
  updated: string
  closed: boolean
  side: string
  price: string | number | null
  events: Event[]
  status: string
  remaining: string | number
}
const sec = (ns: string) => Number(ns) / 1e9
const price = (value: unknown) => Number.isFinite(Number(value)) && Number(value) > 0

export function chartLevels(
  selected: Order,
  siblings: Order[],
  start: number,
  end: number,
  single: boolean,
) {
  const others = siblings.filter(
    (o) =>
      o.id !== selected.id &&
      sec(o.created) < end &&
      (!o.closed || sec(o.updated) >= start) &&
      price(o.price),
  )
  others.sort((a, b) => Number(a.closed) - Number(b.closed) || sec(b.updated) - sec(a.updated))
  const levels = [selected, ...(single ? [] : others.slice(0, 7))].map((o, index) => {
    const changes = o.events
      .filter((e) => (e.kind === 'OrderInitialized' || e.kind === 'OrderUpdated') && price(e.price))
      .map((e) => ({ at: sec(e.ns), value: Number(e.price) }))
    if (price(o.price) && !changes.length) changes.push({ at: sec(o.created), value: Number(o.price) })
    const finish = o.closed ? sec(o.updated) : end
    const segments = changes
      .map((c, i) => ({
        ...c,
        until: changes[i + 1]?.at ?? finish,
        next: changes[i + 1]?.value,
        final: i === changes.length - 1,
      }))
      .filter((c) => c.at < end && c.until >= start && c.until >= c.at)
    const fills = o.events.filter(
      (e) => e.kind === 'OrderFilled' && price(e.last_px) && sec(e.ns) >= start && sec(e.ns) < end,
    )
    return { o, index, segments, fills, color: o.side === 'BUY' ? '#00dbc1' : '#ff8294' }
  })
  const values = levels.flatMap((l) => [
    ...l.segments.map((s) => s.value),
    ...l.fills.map((e) => Number(e.last_px)),
  ])
  return { levels, values, total: others.length + 1 }
}
