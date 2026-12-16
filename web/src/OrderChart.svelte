<script lang="ts">
  import { t, format } from './i18n'
  import { chartLevels } from './orderLevels'
  import { ArrowUpRight, ArrowDownRight } from '@lucide/svelte'
  import { statuses } from './orders'
  export let explain: () => void
  export let siblings: any[]
  export let select: (id: string) => void
  let single = false

  export let run: any
  export let order: any
  let width = 620
  let hover = -1
  $: all = run.candles || []
  $: training = run.mode === 'Training'
  $: history = run.mode === 'Backtest'
  $: endpoint = Number(order?.updated) / 1e9
  $: anchor = all.findIndex((b: any) => b[0] >= endpoint)
  $: maxCount = width < 480 ? 39 : 69
  $: end = history && anchor >= 0 ? Math.min(all.length, Math.max(maxCount, anchor + 10)) : all.length
  $: rows = all.slice(Math.max(0, end - maxCount), end)
  // A minute bid bar is not the hourly trade bar evaluated by the strategy.
  $: signalAt =
    order?.decision?.close && (history || training) ? Math.floor(Number(order.decision.ns) / 1e9) : null
  $: signalIndex =
    signalAt == null
      ? -1
      : rows.findIndex((b: any) => b[0] === signalAt && Number(b[4]) === Number(order.decision.close))
  $: H = width < 480 ? 188 : 227
  $: digits = Math.max(
    2,
    ...[run.price_step, order?.price, ...rows.map((b: any) => b[4])].map((v) =>
      Math.min(9, String(v).split('.')[1]?.length || 0),
    ),
  )
  $: gutter = Math.max(
    65,
    13 +
      Math.max(order?.price ? $format.price(order.price).length : 0, $format.num(hi, digits).length) * 7,
  )
  $: W = Math.max(120, width - gutter - 9)
  $: step = W / Math.max(1, rows.length)
  $: until = rows.length ? rows.at(-1)[0] + (history ? 3600 : training ? 1 : 60) : 0
  $: context = order
    ? chartLevels(order, siblings, rows[0]?.[0] ?? 0, until, single)
    : { levels: [], values: [], total: 0 }
  $: hi = Math.max(...rows.map((b: any) => +b[2]), ...context.values, +order?.price || -Infinity)
  $: lo = Math.min(...rows.map((b: any) => +b[3]), ...context.values, +order?.price || Infinity)
  $: range = Math.max(hi - lo, 10 * 10 ** -digits)
  $: y = (n: number) => 24 + ((hi - n) / range) * (H - 48)
  $: line = order?.price ? y(+order.price) : -Infinity
  $: latest = rows.at(-1)
  $: lastY = latest ? y(+latest[4]) : -1
  $: color = order?.side === 'BUY' ? '#00dbc1' : '#ff8294'
  $: xAt = (ts: number) =>
    ts >= until ? W : Math.max(0, (rows.findLastIndex((b: any) => b[0] <= ts) + 0.5) * step)
  $: labelY =
    width < 480 ||
    context.levels.some((l) =>
      l.segments.some((seg) => xAt(seg.at) < 132 && Math.abs(y(seg.value) - line) < 18),
    )
      ? 11
      : line
  function show(i: number) {
    hover = i
  }
</script>

<div class="plot" bind:clientWidth={width}>
  {#if rows.length}
    <div class="ohlc">
      {#if rows[hover] && training}
        {$format.clock(rows[hover][0])} · {$t('Спрос')} {$format.price(rows[hover][4])} ₽
      {:else if rows[hover]}{$format.date(rows[hover][0])}
        {$format.clock(rows[hover][0]).slice(0, training ? 8 : 5)} · O {$format.price(rows[hover][1])} H {$format.price(
          rows[hover][2],
        )} L {$format.price(rows[hover][3])} C {$format.price(rows[hover][4])}
      {:else}{history
          ? $t('Сделки · 1 ч')
          : run.mode === 'DEMO'
            ? $t('Цена · 1 мин')
            : training
              ? $t('Лучшая покупка · 1 с')
              : $t('Лучшая покупка · 1 мин')} ·
        {$format.date(latest[0])}
        {$t('· МСК')}{/if}
    </div>
    <svg
      role="img"
      aria-label={order ? $t('Свечи и лимитная цена заявки') : $t('Лучшая покупка · 1 с')}
      style="display:block"
      width="100%"
      height={H + 24}
    >
      {#each [0, 1, 2, 3, 4] as n}
        {@const v = hi - (n * range) / 4}
        <line x1="0" x2={W} y1={y(v)} y2={y(v)} stroke="#333338" stroke-dasharray="3 4" />
        {#if Math.abs(y(v) - line) > 20 && Math.abs(y(v) - lastY) > 18}<text
            x={width - 2}
            y={y(v) + 4}
            text-anchor="end"
          >
            {$format.num(v, digits)}
          </text>{/if}
      {/each}
      {#if signalIndex >= 0 && signalAt !== null}
        {@const x = step * (signalIndex + 0.5)}
        <g class="decision-marker" data-ns={order.decision.ns}>
          <rect x={x - step / 2} y="0" width={step} height={H} fill="#ffca68" opacity=".11" />
          <line x1={x} x2={x} y1="0" y2={H} stroke="#ffca68" stroke-dasharray="3 4" />
          <path d={'M ' + (x - 5) + ' ' + H + ' h10 l-5 -7 z'} fill="#ffca68" />
        </g>
      {/if}
      {#each rows as b, i}
        {@const c = +b[4] >= +b[1] ? '#00cbb3' : '#f46c82'}
        {@const x = step * (i + 0.5)}
        {#if training}
          {#if i > 0}<line
              x1={x - step}
              x2={x}
              y1={y(rows[i - 1][4])}
              y2={y(b[4])}
              stroke="#acb8d1"
              stroke-width="1.7"
            />{/if}
          <circle cx={x} cy={y(b[4])} r={step > 12 ? 2.5 : 1.5} fill="#acb8d1" />
        {:else}
          <line x1={x} x2={x} y1={y(+b[2])} y2={y(+b[3])} stroke={c} />
          <rect
            x={x - step * 0.33}
            width={step * 0.66}
            y={Math.min(y(b[1]), y(b[4]))}
            height={Math.max(1.5, Math.abs(y(b[1]) - y(b[4])))}
            fill={c}
            rx=".7"
          />
        {/if}
        {#if i % Math.max(1, Math.ceil(rows.length / (training ? Math.max(1, Math.floor(W / 85)) : width < 480 ? 4 : 6))) === 0}
          <text x={Math.max(x, training ? 30 : 18)} y={H + 17} text-anchor="middle">
            {history ? $format.date(b[0]).slice(0, 5) : $format.clock(b[0]).slice(0, training ? 8 : 5)}
          </text>
        {/if}
      {/each}
      {#if Math.abs(lastY - line) > 22}
        <line x1="0" x2={W} y1={lastY} y2={lastY} stroke="#949eaf" stroke-dasharray="2 4" />
        <rect
          width={gutter - 2}
          height="19"
          x={width - gutter}
          y={lastY - 10}
          rx="3"
          fill="#40434e"
        /><text x={width - 5} y={lastY + 3} text-anchor="end" fill="#fff">
          {$format.price(latest[4])}
        </text>
      {/if}
      {#each context.levels.slice().reverse() as level (level.o.id)}
        <g class="order-level" data-client={level.o.id} opacity={level.index ? 0.8 : 1}>
          {#each level.segments as segment}
            {@const x1 = xAt(segment.at)}
            {@const x2 = xAt(segment.until)}
            {@const py = y(segment.value)}
            <line
              {x1}
              {x2}
              y1={py}
              y2={py}
              stroke={level.color}
              stroke-dasharray={level.index ? '6 3' : undefined}
              stroke-width={level.index ? 1.6 : 2.5}
            />
            {#if x1 > 0}
              <path
                class="limit-marker"
                stroke="#111113"
                stroke-width="1.5"
                d={'M ' + x1 + ' ' + (py - 5) + 'l5 5 -5 5 -5 -5 Z'}
                fill={level.color}
              />
            {/if}
            {#if segment.next && segment.until < until}
              <line
                class="reprice"
                x1={x2}
                {x2}
                y1={py}
                y2={y(segment.next)}
                stroke={level.color}
                stroke-width="2"
                stroke-dasharray="2 2"
              />
            {:else if segment.final && level.o.closed && segment.until < until && level.o.status !== 'FILLED'}
              <path
                d={'M ' + (x2 - 4) + ' ' + (py - 4) + 'l8 8m-8 0 8 -8'}
                stroke="#eee"
                stroke-width="2"
              />
            {/if}
          {/each}
          {#each level.fills as e}
            <circle
              class="fill-marker"
              cx={xAt(Number(e.ns) / 1e9)}
              cy={y(Number(e.last_px))}
              r={level.index ? 4 : 5}
              fill="#121216"
              stroke={level.color}
              stroke-width="2.5"
            />
          {/each}
        </g>
      {/each}
      {#if order?.price}
        <line
          x1="0"
          x2={W}
          y1={line}
          y2={line}
          stroke={color}
          stroke-opacity=".4"
          stroke-dasharray="3 4"
        />
        <rect x="0" y={labelY - 11} width="122" height="22" rx="4" fill="#171c1e" stroke={color} />
        <text x="8" y={labelY + 4} fill={color}>
          {order.side === 'BUY' ? $t('ПОКУПКА') : $t('ПРОДАЖА')} · {order.qty}
          {$t('шт.')}
        </text>
        <rect
          class="limit-price"
          x={width - gutter}
          y={line - 11}
          width={gutter - 2}
          height="22"
          rx="4"
          fill={color}
        />
        <text x={width - 5} y={line + 4} text-anchor="end" fill="#101214" font-weight="bold">
          {$format.price(order.price)}
        </text>
      {/if}
      {#if rows[hover]}<line
          x1={(hover + 0.5) * step}
          x2={(hover + 0.5) * step}
          y1="0"
          y2={H}
          stroke="#a1a1ad"
          stroke-dasharray="2 4"
        />{/if}
      {#each rows as b, i}<rect
          role="presentation"
          x={step * i}
          y="0"
          height={H}
          width={step}
          fill="transparent"
          on:pointerenter={() => show(i)}
          on:pointerleave={() => show(-1)}
        />{/each}
    </svg>
    {#if signalIndex >= 0 && signalAt !== null}
      <button class="decision-time" type="button" on:click={explain}>
        <span>▲ {$t('Свеча решения')}</span>
        {$format.date(signalAt)} · {$format.clock(signalAt)}
        {$t('МСК')}
      </button>
    {/if}
    {#if context.total > 1 || single}
      <div class="level-controls">
        <span>{$t('Заявки на графике')} · {context.levels.length} / {context.total}</span>
        <button type="button" class="text" on:click={() => (single = !single)}>
          {single ? $t('Показать соседние') : $t('Только выбранная')}
        </button>
      </div>
      {#if !single}
        <div class="level-list">
          {#each context.levels as l (l.o.id)}
            <button
              type="button"
              class="level"
              aria-pressed={!l.index}
              style:--accent={l.color}
              title={l.o.id}
              aria-label={[
                $t(l.o.side === 'BUY' ? 'Покупка' : 'Продажа'),
                $format.decimal(l.o.price),
                $t(statuses[l.o.status] || l.o.status),
                l.o.id,
              ].join(' · ')}
              on:click={() => select(l.o.id)}
            >
              <b>
                {#if l.o.side === 'BUY'}<ArrowUpRight size={15} />{:else}<ArrowDownRight
                    size={15}
                  />{/if}
                {l.o.price ? $format.price(l.o.price) : '—'}
              </b>
              <span>
                {l.o.closed
                  ? $t(statuses[l.o.status] || l.o.status)
                  : $t('Осталось') + ' ' + l.o.remaining}
              </span>
            </button>
          {/each}
        </div>
      {/if}
    {/if}
  {:else}<p>{$t('Пока нет котировок для графика.')}</p>{/if}
</div>

<style>
  .decision-time {
    background: transparent;
    color: #c2c2ce;
    border: none;
    display: flex;
    gap: 6px 12px;
    flex-wrap: wrap;
    font-size: 11px;
    padding: 8px 0;
  }
  .decision-time span {
    color: #ffca68;
  }

  .level-controls,
  .level-list {
    display: flex;
    flex-wrap: wrap;
    gap: 6px;
    align-items: center;
    font-size: 12px;
    color: #b5b6c1;
  }
  .level-controls {
    justify-content: space-between;
    margin: 7px 0;
  }
  .level-controls button {
    font-size: 12px;
    padding: 6px 0;
  }
  .level {
    flex: 1 1 98px;
    max-width: 210px;
    padding: 7px 9px;
    background: #212126;
    display: grid;
    gap: 3px;
    justify-content: start;
    text-align: left;
    border: 1px solid transparent;
    font-size: 11px;
    color: #b5b6c1;
  }
  .level b {
    display: flex;
    align-items: center;
    gap: 4px;
    font: 13px var(--mono);
    color: var(--accent);
  }
  .level[aria-pressed='true'],
  .level:hover {
    border-color: var(--accent);
    background: #17191d;
  }
  .plot {
    min-width: 0;
    margin-top: 8px;
  }
  .ohlc {
    min-height: 28px;
    color: #999da9;
    font: 11px var(--mono);
    line-height: 14px;
    overflow-wrap: anywhere;
  }
  text {
    font: 11px var(--mono);
  }
  text:not([fill]) {
    fill: #999ca9;
  }
</style>
