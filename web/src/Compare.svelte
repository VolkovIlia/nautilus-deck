<script lang="ts">
  import { Download, X } from '@lucide/svelte'
  import { t, format } from './i18n'
  export let signals: Record<string, string>
  export let reports: any[]
  export let remove: (id: string) => void
  export let download: (value: any, filename: string) => void
  const colors = ['#14d9c0', '#ae99ff', '#ffbc66']
  const letter = (i: number) => 'ABC'[i]
  const identical = (items: any[], getter: (r: any) => any) =>
    items.every((r) => getter(r) === getter(items[0]))
  const date = (day: string) => Date.parse(day + 'T00:00:00Z') / 1000
  let width = 620,
    cursor = -1
  $: first = reports[0]
  $: points = first.daily
  $: sameWindow = identical(reports, (r) => r.window.join('/'))
  $: sameInstrument = identical(reports, (r) => [r.symbol, r.venue, r.currency].join('/'))
  $: sameDays = identical(reports, (r) => r.daily.map((p: any) => p.time).join('/'))
  $: graph = reports.length > 1 && sameWindow && sameInstrument && sameDays && points.length > 1
  $: known = reports.every((r) => r.evidence?.sha256)
  $: sameBars = known && identical(reports, (r) => r.evidence.sha256)
  $: sameFee = identical(reports, (r) => Number(r.fee))
  $: active = cursor < 0 ? points.length - 1 : Math.min(cursor, points.length - 1)
  $: values = reports.flatMap((r) => r.daily.map((p: any) => p.value))
  $: hi = Math.max(0, ...values)
  $: lo = Math.min(0, ...values)
  $: top = hi === lo ? 1 : hi
  $: w = Math.max(100, width - 68)
  $: x = (i: number) => 8 + (w * i) / Math.max(1, points.length - 1)
  $: y = (v: number) => 14 + (166 * (top - v)) / (top - lo)
  $: ticks = Array.from(
    { length: Math.min(points.length, width > 550 ? 5 : 3) },
    (_, i) => i / Math.max(1, Math.min(points.length, width > 550 ? 5 : 3) - 1),
  )
  function point(e: PointerEvent) {
    const bounds = (e.currentTarget as SVGSVGElement).getBoundingClientRect()
    cursor = Math.max(
      0,
      Math.min(points.length - 1, Math.round(((e.clientX - bounds.left - 8) / w) * (points.length - 1))),
    )
  }
  $: money = (r: any, value: string | null) =>
    value == null ? '—' : $format.decimal(value, ' ' + r.currency)
  $: pct = (n: any) => (n == null ? '—' : $format.num(n) + '%')
  $: metrics = [
    [$t('Доходность'), (r: any) => pct(r.return_pct)],
    ['PnL', (r: any) => money(r, r.net)],
    [$t('Просадка'), (r: any) => pct(+r.drawdown * 100)],
    [$t('Комиссии'), (r: any) => money(r, r.commission)],
    [$t('Ставка комиссии'), (r: any) => $format.decimal(String(+(+r.fee * 100).toFixed(6))) + '%'],
    [$t('Заявки'), (r: any) => r.orders],
    [$t('Закрытые позиции'), (r: any) => r.positions ?? '—'],
    ['Sharpe', (r: any) => $format.decimal(r.sharpe)],
    [$t('Удержание'), (r: any) => pct(r.hold)],
  ] as [string, (r: any) => string][]
</script>

<section class="compare panel">
  <header>
    <h2>{$t('Сравнение бэктестов')} · {reports.length}/3</h2>
    <button class="text" on:click={() => download(reports, 'backtests')}>
      <Download size={15} /> JSON
    </button>
  </header>
  <div class="runs" style:--n={reports.length}>
    {#each reports as r, i (r.id)}
      <div class="run" style:--accent={colors[i]}>
        <header>
          <b>{letter(i)} · {r.name} v{r.version}</b><button
            class="icon"
            aria-label={$t('Убрать') + ' ' + letter(i)}
            on:click={() => remove(r.id)}
          >
            <X size={15} />
          </button>
        </header>
        <div class="score">
          <strong class:teal={r.return_pct >= 0} class:red={r.return_pct < 0}>
            {pct(r.return_pct)}
          </strong>
          {money(r, r.net)}
        </div>
        {r.symbol} · {r.venue} · {r.engine === 'standard' ? 'NautilusTrader' : 'T-Bank'}
        <small>{$format.date(date(r.window[0]))} – {$format.date(date(r.window[1]))}</small>
        <small>
          {r.plugin || signals[r.signal] || r.signal} · {r.fast}/{r.slow} · {$t('Отступ цены, тиков')}
          {r.ticks} · {r.allocation}%
        </small>
        <small>{r.data ? 'Parquet · ' + r.data : $t('Учебные свечи')} · {r.id.slice(0, 8)}</small>
        {#if r.training}<small>{$t('Обучение')} · {$format.period(r.training)}</small>{/if}
      </div>
    {/each}
  </div>
  {#if reports.length === 1}
    <p>
      {$t(
        'Выберите ещё один завершённый запуск. Выбор сохраняется при переходе между страницами истории.',
      )}
    </p>
  {:else}
    {#if !sameInstrument || !sameWindow || !sameDays}
      <p class="warning">
        {$t(
          'График доступен для одного инструмента, валюты и одинаковых дат проверки. Сравните условия запусков.',
        )}
      </p>
    {:else if !known}
      <p class="warning">
        {$t('В старом отчёте нет контрольной суммы свечей. Совпадение данных не проверено.')}
      </p>
    {:else if !sameBars}
      <p class="warning">{$t('Входные свечи различаются. Проверьте источники данных и прогрев.')}</p>
    {:else}
      <small class="teal">
        {$t('Входные свечи совпадают')} · {first.evidence.bars} · SHA-256 {first.evidence.sha256.slice(
          0,
          12,
        )}
      </small>
    {/if}
    {#if !sameFee}<p class="warning">{$t('В запусках разные ставки комиссии.')}</p>{/if}
    {#if reports.some((r) => r.data === '')}<small>
        {$t('Синтетические цены · результаты не отражают торговлю на бирже')}
      </small>{/if}
    {#if graph}
      <div class="graph" bind:clientWidth={width}>
        <header>
          <h3>{$t('Доходность по дням')}</h3>
          <span>{$format.date(date(points[active].time))}</span>
        </header>
        <div class="readout">
          {#each reports as r, i}<b style:color={colors[i]}>
              {letter(i)}
              {pct(r.daily[active].value)}
            </b>{/each}
        </div>
        <svg
          role="img"
          aria-label={$t('Доходность по дням')}
          {width}
          height="211"
          on:pointermove={point}
          on:pointerdown={point}
        >
          {#each [0, 0.25, 0.5, 0.75, 1] as scale}
            {@const v = lo + (top - lo) * scale}
            <line x1="8" x2={w + 8} y1={y(v)} y2={y(v)} stroke="#34343c" stroke-dasharray="3 4" />
            <text x={width - 2} y={y(v) + 4} text-anchor="end">{pct(v)}</text>
          {/each}
          <line x1="8" x2={w + 8} y1={y(0)} y2={y(0)} stroke="#656574" />
          {#each ticks as f}
            {@const idx = Math.round(f * (points.length - 1))}
            <text x={Math.max(17, x(idx))} y="203" text-anchor="middle">
              {$format.date(date(points[idx].time)).slice(0, 5)}
            </text>
          {/each}
          <line x1={x(active)} x2={x(active)} y1="8" y2="184" stroke="#9696a0" stroke-dasharray="2 4" />
          {#each reports as r, i}
            <polyline
              points={r.daily.map((p: any, j: number) => x(j) + ',' + y(p.value)).join(' ')}
              stroke={colors[i]}
              stroke-width="2.3"
              stroke-linejoin="round"
              fill="none"
              stroke-dasharray={i === 1 ? '7 3' : i === 2 ? '2 3' : undefined}
            />
            <circle
              cx={x(active)}
              cy={y(r.daily[active].value)}
              r={5 - i}
              stroke="#17171a"
              fill={colors[i]}
            />
          {/each}
        </svg>
        <input
          aria-label={$t('Дата сравнения')}
          type="range"
          min="0"
          max={points.length - 1}
          step="1"
          value={active}
          on:input={(e) => (cursor = +e.currentTarget.value)}
        />
      </div>
    {/if}
    <table>
      <thead>
        <tr>
          <th>{$t('Показатель')}</th>{#each reports as r, i}<th style:color={colors[i]}>
              {letter(i)}
            </th>{/each}
        </tr>
      </thead>
      <tbody>
        {#each metrics as metric}<tr>
            <th>{metric[0]}</th>{#each reports as r}<td>{metric[1](r)}</td>{/each}
          </tr>{/each}
      </tbody>
    </table>
    <small>
      {$t(
        'Доходность рассчитана от начального капитала на конец каждого торгового дня. Комиссии уже учтены в PnL.',
      )}
    </small>
  {/if}
</section>

<style>
  .compare {
    margin-bottom: 16px;
    overflow-wrap: anywhere;
  }
  header {
    height: auto;
    padding: 0;
    background: transparent;
    border: none;
  }
  .score {
    display: flex;
    align-items: baseline;
    gap: 12px;
    flex-wrap: wrap;
    font: 13px var(--mono);
    margin: 7px 0 11px;
  }
  .score strong {
    font-size: 21px;
  }
  .graph header {
    margin-bottom: 9px;
  }
  header,
  .readout {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 8px;
    flex-wrap: wrap;
  }
  .runs {
    display: grid;
    grid-template-columns: repeat(var(--n), minmax(0, 1fr));
    gap: 10px;
    margin: 15px 0;
  }
  .run {
    background: #202024;
    border-top: 2px solid var(--accent);
    border-radius: 8px;
    padding: 10px 14px;
    font-size: 12px;
  }
  .run b {
    font-size: 14px;
    color: var(--accent);
  }
  .run header {
    flex-wrap: nowrap;
  }
  small {
    display: block;
    color: #a6a7b3;
    line-height: 1.55;
    font-size: 12px;
    margin: 5px 0;
  }
  .graph {
    margin: 18px 0 8px;
    min-width: 0;
  }
  .graph span,
  .readout {
    font: 13px var(--mono);
  }
  .readout {
    justify-content: flex-start;
    gap: 20px;
    margin-top: 8px;
  }
  svg {
    touch-action: pan-y;
    display: block;
  }
  text {
    fill: #a5a6b0;
    font: 11px var(--mono);
  }
  input[type='range'] {
    padding: 0;
    accent-color: var(--teal);
    height: 22px;
    margin: 4px 0;
    width: 100%;
    cursor: ew-resize;
  }
  table {
    width: 100%;
    border-collapse: collapse;
    table-layout: fixed;
    margin: 14px 0;
  }
  th,
  td {
    font: 13px var(--mono);
    text-align: right;
    padding: 10px 4px;
    border-bottom: 1px solid var(--line);
    font-variant-numeric: tabular-nums;
  }
  th:first-child {
    font-family: inherit;
    text-align: left;
    color: #b1b1bd;
  }
  tbody tr:last-child th {
    border-bottom: 0;
  }
  @media (max-width: 760px) {
    .runs {
      grid-template-columns: 1fr;
    }
    .run {
      padding: 6px 10px;
    }
    .run small {
      margin: 2px 0;
    }
    td,
    th {
      font-size: 11px;
      padding: 8px 2px;
    }
    .readout {
      gap: 10px;
      font-size: 12px;
    }
  }
</style>
