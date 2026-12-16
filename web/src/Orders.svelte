<script lang="ts">
  import { t, format } from './i18n'
  import {
    ArrowDownLeft,
    ArrowUpRight,
    Bot,
    Check,
    ChevronRight,
    ClipboardList,
    Copy,
  } from '@lucide/svelte'

  import { statuses, stages, scenarios } from './orders'
  import { executionLabel } from './scope'
  import { canPrice } from './feed'
  import OrderChart from './OrderChart.svelte'
  import Decision from './Decision.svelte'
  import BrokerOrder from './BrokerOrder.svelte'
  export let api: any = null
  import Executions from './Executions.svelte'
  export let runs: any[] = []
  export let demo = false
  export let historical = false
  export let archived = false
  export let action: (op: string, run: any, id: string) => void = () => {}
  export let online = true
  export let liveEnabled = false
  const examples = scenarios()
  export let initialKey = ''
  let selected = initialKey,
    filter = 'all',
    copied = false
  let evidence: Decision
  let top: HTMLElement
  $: entries = (demo ? examples : runs)
    .flatMap((run: any) => (run.order_log || []).map((o: any) => ({ run, o, key: run.id + ':' + o.id })))
    .sort((a: any, b: any) =>
      archived ? 0 : Number(a.o.closed) - Number(b.o.closed) || +b.o.updated - +a.o.updated,
    )
  $: waiting =
    !historical && !demo && !entries.length && runs.length === 1 && runs[0].mode === 'Training'
      ? runs[0]
      : null
  $: opened = entries.filter((x: any) => !x.o.closed)
  $: visible =
    filter === 'all'
      ? entries
      : entries.filter((x: any) => (filter === 'active' ? !x.o.closed : x.o.closed))
  $: if (!selected && visible.length) selected = visible[0].key
  $: pick = visible.find((x: any) => x.key === selected)
  $: order = pick?.o
  $: unit = pick?.run.result?.currency === 'USD' ? 'USD' : '₽'
  $: run = pick?.run
  $: stale = !online || (!demo && !historical && !['running', 'paused'].includes(run?.phase))
  $: current = historical || demo ? run?.candles?.at(-1)?.[4] : run?.bid
  $: trading = !demo && !historical && !stale && !order?.closed
  $: buy = order?.side === 'BUY'
  $: lastEvents = order?.events || []
  $: canReplace = trading && canPrice(run, 'replace', liveEnabled)
  function source(o: any, r: any, translate: (k: string) => string) {
    if (o.origin === 'manual') return translate('Вручную')
    if (o.origin !== 'robot') return translate('Источник неизвестен')
    const name = o.source_name || r.strategy.name
    const version = o.source_version || (archived && !o.restored && r.strategy.version)
    return version ? name + ' · v' + version : name
  }
  let showAll = false
  function choose(k: string) {
    selected = k
    showAll = copied = false
    if (top.getBoundingClientRect().top < 0) top.scrollIntoView({ behavior: 'smooth', block: 'start' })
  }
</script>

<div class="desk" class:historical bind:this={top}>
  {#if waiting}
    <section class="panel pricechart waiting">
      <div class="row heading">
        <span class="ticker">{waiting.strategy.symbol}</span>
        <span class="tag">{$t('Тренажёр')}</span>
        <div class="spacer"></div>
        <strong>{online && waiting.bid ? $format.price(waiting.bid) + ' ₽' : '—'}</strong>
      </div>
      <OrderChart run={waiting} order={null} siblings={[]} explain={() => {}} select={() => {}} />
      {#if !online || waiting.phase === 'stale'}
        <span class="amber">{$t('Снимок устарел')}</span>
      {:else if waiting.phase === 'paused'}
        <span>{$t('Робот на паузе.')}</span>
      {:else if waiting.manual}
        <span>{$t('Ручной режим · сигналы не исполняются')}</span>
      {:else if waiting.warmup && !waiting.warmup.ready}
        <label>
          {$t('Прогрев')} · {waiting.warmup.count} / {waiting.warmup.target}
          <progress value={waiting.warmup.count} max={waiting.warmup.target}></progress>
        </label>
      {:else if waiting.warmup?.ready}
        <span>{$t('Робот ждёт сигнала. Заявок пока нет.')}</span>
      {/if}
    </section>
  {:else if pick}
    <div class="overview">
      <section class="panel pricechart">
        <div class="row heading">
          <span class="ticker">{run.strategy.symbol}</span>
          <span class="tag" class:amber={demo} class:red={run.mode === 'Live'}>
            {run.mode === 'Training' ? $t('Тренажёр') : run.mode}
          </span>
          <div class="spacer"></div>
          <strong>{current ? $format.price(current) + ' ' + unit : '—'}</strong>
        </div>
        <OrderChart
          explain={() => evidence?.reveal()}
          {run}
          {order}
          siblings={archived ? [order] : visible.filter((x) => x.run.id === run.id).map((x) => x.o)}
          select={(id) => choose(run.id + ':' + id)}
        />
        <div class="legend">
          <span class="keyline" class:sell={!buy}></span>{order.closed
            ? $t('Лимит заявки')
            : $t('Цена заявки')}
          <span class="keydiamond" class:sell={!buy}></span>{$t('Выставлена')}
          {#if +order.filled > 0}<span class="keycircle" class:sell={!buy}></span>{$t('Исполнение')}{/if}
          {#if order.status === 'CANCELED'}<span>{$t('✕ Отмена')}</span>{/if}
        </div>
      </section>
      <section class="panel focus">
        <div class="row">
          <Bot size={19} class="teal" />
          <h2>
            {source(order, run, $t)}
          </h2>
          <div class="spacer"></div>
          <span class="status" class:partial={order.status === 'PARTIALLY_FILLED'}>
            {statuses[order.status] ? $t(statuses[order.status]) : order.status}
          </span>
        </div>
        {#if archived}
          <div class="target">
            {executionLabel(run, $t)} · {run.id.slice(0, 8)} · {$format.date(run.observed)}
            {$format.clock(run.observed)} MSK
          </div>
          {#if order.venue_id}<small>{$t('ID заявки на площадке')} · {order.venue_id}</small>{/if}
        {/if}
        {#if !demo && !historical && run.mode !== 'Training'}
          <div class="target" class:red={run.mode === 'Live'}>
            {executionLabel(run, $t)} · {run.id.slice(0, 8)}
          </div>
        {/if}
        {#if order.restored}
          <div class="restored">
            <b>{order.source_run ? $t('Из предыдущего запуска') : $t('Источник неизвестен')}</b>
            {#if order.source_run}<span>{order.source_run}</span>{/if}
            <span>
              {$format.date(+order.created / 1e9)} · {$format.clock(+order.created / 1e9)}
              {$t('МСК')}
            </span>
          </div>
        {/if}
        <div class="side" class:sell={!buy}>
          {#if buy}<ArrowDownLeft size={21} />{$t('Покупка')}{:else}<ArrowUpRight size={21} />{$t(
              'Продажа',
            )}{/if}
          <span>{order.qty} × {$format.price(order.price)} {unit}</span>
        </div>
        <div class="progress-label">
          {$t('Исполнено')} <b>{order.filled} {$t('из')} {order.qty} {$t('шт.')}</b>
        </div>
        <progress max={+order.qty} value={+order.filled}></progress>
        <div class="metrics">
          <div>
            {order.closed ? $t('Не исполнено') : $t('Осталось')}<b>{order.remaining} {$t('шт.')}</b>
          </div>
          <div>{$t('Средняя цена')}<b>{order.avg ? $format.price(order.avg) + ' ' + unit : '—'}</b></div>
          <div>{$t('Сумма заявки')}<b>{$format.num(+order.price * +order.qty)} {unit}</b></div>
        </div>
        {#if +order.filled > 0 || lastEvents.some((e: any) => e.kind === 'OrderFilled')}{#key pick.key}<Executions
              {order}
              {run}
            />{/key}{/if}
        {#if api && !demo && ['Sandbox', 'Live'].includes(run.mode) && order.venue_id && (!run.adapter || run.adapter === 'tbank')}
          {#key JSON.stringify([run.id, order.id, order.venue_id])}<BrokerOrder
              {api}
              {run}
              {order}
            />{/key}
        {/if}
        {#if order.decision}
          {#key pick.key}<Decision bind:this={evidence} data={order.decision} {unit} />{/key}
        {/if}
        {#if stale && !historical}<p class="warning">
            {$t('Связь потеряна. Показан последний снимок.')}
          </p>{/if}
        <div class="trace">
          {#each lastEvents.slice(showAll ? 0 : -5) as e}
            <div>
              <time>
                {#if $format.date(+e.ns / 1e9) !== $format.date(+order.created / 1e9)}{$format
                    .date(+e.ns / 1e9)
                    .slice(0, 5)} ·
                {/if}{$format.clock(+e.ns / 1e9)}
              </time><em></em><span>
                {e.kind === 'OrderInitialized' && order.origin !== 'robot'
                  ? $t('Создана')
                  : stages[e.kind]
                    ? $t(stages[e.kind])
                    : e.kind}
              </span>
              {#if e.last_qty}<b>{e.last_qty} × {$format.price(e.last_px)}</b>{:else if e.price}<b>
                  {$format.price(e.price)}
                  {unit}
                </b>{/if}
            </div>
            {#if e.reason}<small class="red">{e.reason}</small>{/if}
          {/each}
        </div>
        <div class="footnote">
          <button
            type="button"
            class="id"
            title={$t('Скопировать ID')}
            on:click={async () => {
              await navigator.clipboard.writeText(order.id)
              copied = true
            }}
          >
            {order.id}{#if copied}<Check size={12} />{:else}<Copy size={12} />{/if}
          </button>
          {#if lastEvents.length > 5}<button
              type="button"
              class="text"
              on:click={() => (showAll = !showAll)}
            >
              {showAll ? $t('Свернуть') : $t('Все события')}
            </button>{:else}{$format.date(+order.created / 1e9)}{/if}
        </div>
        {#if trading}<div class="row controls">
            <button
              type="button"
              disabled={!canReplace}
              on:click={() => action('replace', run, order.id)}
            >
              {$t('Изменить цену')}
            </button>
            <button type="button" class="danger" on:click={() => action('cancel', run, order.id)}>
              {$t('Отменить заявку')}
            </button>
          </div>{/if}
      </section>
    </div>
  {/if}
  {#if selected && !pick}
    <div class="selection-lost">
      <span>{$t('Выбранная заявка вышла из списка. Выберите другую строку.')}</span>
      {#if visible.length}<button type="button" on:click={() => choose(visible[0].key)}>
          {$t('К первой заявке')}
        </button>{/if}
    </div>
  {/if}
  <section class="panel ledger">
    <div class="row tabs">
      <ClipboardList size={18} class="teal" />
      <h2>
        {archived
          ? $t('Снимки заявок')
          : runs[0]?.mode === 'Training'
            ? $t('Заявки тренажёра')
            : historical
              ? runs[0]?.mode === 'Backtest'
                ? $t('Заявки бэктеста')
                : $t('Заявки узла')
              : $t('Заявки роботов')}
      </h2>
      <div class="spacer"></div>
      <div class="row filters">
        {#each [['all', $t('Все'), entries.length], ['active', archived ? $t('Открыты на снимке') : $t('Активные'), opened.length], ['closed', $t('Завершённые'), entries.length - opened.length]] as f}
          <button
            type="button"
            class:chosen={filter === f[0]}
            on:click={() => {
              filter = String(f[0])
              selected = ''
              showAll = false
            }}
          >
            {f[1]}
            {f[2]}
          </button>
        {/each}
      </div>
    </div>
    <div class="columns">
      <span>{$t('Время · МСК')}</span><span>{$t('Инструмент')}</span><span>{$t('Источник')}</span><span>
        {$t('Сторона')}
      </span><span>
        {$t('Лимит')}
      </span><span>{$t('Исполнено')}</span><span>{$t('Статус')}</span>
    </div>
    <div class="ledgerbody">
      {#each visible as item (item.key)}
        {@const o = item.o}
        <button
          type="button"
          class="orderrow"
          aria-pressed={pick?.key === item.key}
          on:click={() => choose(item.key)}
        >
          <time>
            {$format.clock(+o.created / 1e9)}{#if historical}<small>
                {$format.date(+o.created / 1e9)}
              </small>{/if}
          </time>
          <strong>{item.run.strategy.symbol}</strong>
          <span class="source">
            {source(o, item.run, $t)}{#if o.restored && o.source_run}<small class="teal">
                {$t('Из предыдущего запуска')}
              </small>{/if}{#if archived || (!historical && !demo)}<small>
                {executionLabel(item.run, $t)}
              </small>{/if}
          </span>
          <span class="dir" class:sell={o.side === 'SELL'}>
            {#if o.side === 'BUY'}<ArrowDownLeft size={14} /> {$t('Покупка')}{:else}<ArrowUpRight
                size={14}
              />
              {$t('Продажа')}{/if}
          </span>
          <span class="limit">{$format.price(o.price)} {unit}</span>
          <span class="amount">
            {o.filled} / {o.qty}<progress max={+o.qty} value={+o.filled}></progress>
          </span>
          <span
            class="condition"
            class:partial={o.status === 'PARTIALLY_FILLED'}
            class:teal={o.status === 'FILLED'}
            class:red={['REJECTED', 'DENIED'].includes(o.status)}
          >
            {statuses[o.status] ? $t(statuses[o.status]) : o.status}
          </span><ChevronRight size={14} />
        </button>
      {:else}<p>{$t('Нет заявок в этой группе')}</p>{/each}
    </div>
  </section>
</div>

<style>
  .target {
    margin: 8px 0;
    font: 12px var(--mono);
    color: #b2b5c2;
    overflow-wrap: anywhere;
  }
  .selection-lost {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 10px;
    flex-wrap: wrap;
    font-size: 13px;
    color: #edc16e;
    margin: 12px 0;
  }
  .source small {
    white-space: normal;
    overflow-wrap: anywhere;
  }

  .restored {
    display: grid;
    gap: 4px;
    padding: 10px 12px;
    background: #102e2e;
    border-radius: 6px;
    color: var(--teal);
    font-size: 12px;
    overflow-wrap: anywhere;
  }
  .restored span {
    font: 11px var(--mono);
    color: #bfced1;
  }
  .focus h2 {
    overflow-wrap: anywhere;
    min-width: 0;
  }

  .desk {
    margin: 0 0 18px;
    scroll-margin-top: 12px;
    min-width: 0;
  }
  .overview {
    display: grid;
    grid-template-columns: minmax(0, 1.8fr) minmax(365px, 1fr);
    gap: 16px;
    margin-bottom: 16px;
  }
  .heading .ticker {
    font-size: 21px;
    font-weight: 640;
    letter-spacing: -0.7px;
  }
  .heading strong {
    font: 19px var(--mono);
  }
  .waiting {
    margin-bottom: 16px;
    color: var(--muted);
    font-size: 13px;
    gap: 8px;
  }
  .waiting label {
    margin: 0;
  }
  .waiting .heading {
    color: #eee;
  }
  .pricechart {
    display: flex;
    flex-direction: column;
    justify-content: space-between;
  }
  .legend,
  .progress-label,
  .footnote,
  .side,
  .trace div,
  .metrics {
    display: flex;
    align-items: center;
  }
  .legend {
    gap: 7px;
    font-size: 12px;
    color: #acaebb;
    padding-top: 10px;
  }
  .keydiamond {
    height: 7px;
    width: 7px;
    transform: rotate(45deg);
    background: var(--teal);
    margin-left: 7px;
  }
  .keydiamond.sell {
    background: #ff8294;
  }
  .keyline {
    width: 20px;
    border-top: 2px dashed var(--teal);
  }
  .keycircle {
    width: 10px;
    height: 10px;
    border: 2px solid var(--teal);
    border-radius: 100%;
    margin-left: 12px;
  }
  .sell {
    color: #ff8294 !important;
    border-color: #ff8294 !important;
  }
  .status {
    background: #2c2d35;
    color: #dddde6;
    font-size: 11px;
    padding: 5px 8px;
    border-radius: 4px;
  }
  .partial {
    color: #f3be62 !important;
  }
  .status.partial {
    background: #352c1f;
  }
  .side {
    gap: 6px;
    color: var(--teal);
    font-weight: 550;
    font-size: 19px;
    letter-spacing: -0.5px;
    margin: 18px 0;
  }
  .side span {
    font: 17px var(--mono);
    color: #eee;
    margin-left: auto;
  }
  .progress-label,
  .footnote {
    justify-content: space-between;
    color: #a6a7b3;
    font-size: 12px;
  }
  .progress-label b,
  .metrics b,
  .trace b {
    font: 13px var(--mono);
    color: #eee;
  }
  .focus progress {
    margin: 8px 0 15px;
    height: 6px;
  }
  .metrics {
    justify-content: space-between;
    gap: 7px;
    font-size: 11px;
    color: #a6a7b3;
  }
  .metrics b {
    display: block;
    margin-top: 5px;
    white-space: nowrap;
  }
  .trace {
    border-top: 1px solid #303036;
    border-bottom: 1px solid #303036;
    padding: 10px 0;
    margin: 16px 0 10px;
  }
  .trace div {
    gap: 10px;
    height: 26px;
    font-size: 12px;
  }
  .trace time,
  .footnote,
  .id {
    font: 11px var(--mono);
    color: #989aa8;
  }
  .trace em {
    width: 6px;
    height: 6px;
    background: #00cfbe;
    border-radius: 50%;
    position: relative;
  }
  .trace div:not(:last-child) em:after {
    content: '';
    position: absolute;
    top: 6px;
    left: 2px;
    height: 20px;
    width: 1px;
    background: #335954;
  }
  .trace b {
    margin-left: auto;
    font-size: 11px;
  }
  .id {
    background: none;
    border: none;
    padding: 0;
    white-space: normal;
    overflow-wrap: anywhere;
    text-align: left;
  }
  .controls {
    margin-top: 12px;
  }
  .controls button {
    flex: 1;
  }
  .filters {
    gap: 3px;
  }
  .filters button {
    font-size: 12px;
    padding: 6px 10px;
    background: transparent;
    border: 0;
    color: #a2a3ae;
  }
  .columns,
  .orderrow {
    display: grid;
    grid-template-columns: 0.94fr 1fr 1.24fr 1fr 1fr 1fr 1.48fr 14px;
    align-items: center;
    gap: 9px;
    text-align: left;
    padding: 14px 12px;
    width: 100%;
    font-size: 13px;
    border: 0;
    border-bottom: 1px solid var(--line);
    border-radius: 0;
    background: transparent;
  }
  .columns {
    padding-top: 20px;
    color: #989aa6;
    font-size: 12px;
  }
  .orderrow:hover {
    background: #242429;
  }
  .orderrow[aria-pressed='true'] {
    background: #152c2b;
    box-shadow: inset 3px 0 var(--teal);
  }
  .orderrow time,
  .limit,
  .amount {
    font: 12px var(--mono);
    color: #d7d9de;
  }
  .orderrow strong {
    font-weight: 550;
  }
  .orderrow time {
    color: #a7a9b5;
  }
  .orderrow progress {
    margin-top: 5px;
    width: 75%;
    height: 3px;
  }
  .dir {
    display: flex;
    align-items: center;
    gap: 3px;
    color: var(--teal);
  }
  .source,
  .condition {
    font-size: 12px;
    color: #c1c2cb;
    white-space: normal;
    overflow-wrap: anywhere;
  }
  .ledgerbody {
    max-height: 340px;
    overflow: auto;
  }
  .historical .overview {
    grid-template-columns: minmax(0, 1.4fr) minmax(340px, 1fr);
  }
  @media (max-width: 1110px) {
    .overview,
    .historical .overview {
      grid-template-columns: minmax(0, 1fr) minmax(320px, 1fr);
    }
    .columns,
    .orderrow {
      padding-inline: 7px;
      gap: 6px;
    }
    .ledger {
      padding-inline: 12px;
    }
  }
  @media (max-width: 780px) {
    .overview,
    .historical .overview {
      display: flex;
      flex-direction: column;
      gap: 10px;
      margin-bottom: 10px;
    }
    .pricechart,
    .focus,
    .ledger {
      padding: 14px;
    }
    .side {
      margin: 13px 0;
      font-size: 17px;
    }
    .side span {
      font-size: 16px;
    }
    .heading strong {
      font-size: 17px;
    }
    .trace {
      margin: 12px 0 8px;
      padding: 6px 0;
    }
    .trace div {
      height: 23px;
    }
    .tabs {
      flex-wrap: wrap;
    }
    .filters {
      width: 100%;
      justify-content: space-between;
    }
    .filters button {
      padding: 6px 7px !important;
      font-size: 11px;
    }
    .columns,
    .orderrow :global(svg) {
      display: none;
    }
    .orderrow {
      grid-template-columns: 1fr 1fr 1fr;
      grid-template-areas: 'asset side price' 'source qty status' 'time qty status';
      gap: 5px;
      font-size: 12px;
      padding: 12px 8px !important;
    }
    .orderrow strong {
      grid-area: asset;
    }
    .dir {
      grid-area: side;
    }
    .limit {
      grid-area: price;
      text-align: right;
    }
    .amount {
      grid-area: qty;
    }
    .condition {
      grid-area: status;
      text-align: right;
    }
    .source {
      grid-area: source;
    }
    .orderrow time {
      grid-area: time;
      font-size: 11px;
    }
    .metrics b {
      font-size: 12px;
    }
    .legend {
      font-size: 11px;
      padding-top: 4px;
      flex-wrap: wrap;
      gap: 5px;
    }
  }
</style>
