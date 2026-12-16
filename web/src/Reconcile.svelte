<script lang="ts">
  import { RefreshCw, ListChecks } from '@lucide/svelte'
  import { statuses } from './orders'
  import { format, t } from './i18n'
  export let snapshot: any
  export let account: string
  export let refresh: () => void
  export let now: number
  export let online: boolean
  export let node: any
  const walletFields: Record<string, string> = {
    free: 'cash',
    locked: 'cash_locked',
    total: 'cash_total',
  }
  function unchanged(run: any, comparison: any) {
    if (!run || run.phase !== comparison.phase || run.units !== comparison.units) return false
    if (
      comparison.wallet &&
      comparison.wallet.rows.some((row: any) => row.local !== (run[walletFields[row.field]] ?? null))
    )
      return false
    const working = (run.order_log || []).filter((o: any) => !o.closed)
    const previous = comparison.rows.filter((r: any) => r.local)
    if (working.length !== previous.length) return false
    const byId = new Map<string, any>(working.map((o: any) => [o.id, o]))
    return previous.every((r: any) => {
      const o = byId.get(r.client)
      return (
        o &&
        o.venue_id === r.venue &&
        ['qty', 'price', 'status', 'side', 'filled'].every((k) => o[k] === r.local[k])
      )
    })
  }
  $: c = snapshot.comparison
  $: stale =
    !online ||
    !unchanged(node, c) ||
    now - snapshot.started > 65 ||
    !['running', 'paused'].includes(c.phase) ||
    !c.updated ||
    Math.abs(snapshot.observed - c.updated) > 8
  let labels: Record<string, string>
  $: labels = {
    free: $t('Свободно'),
    locked: $t('Заблокировано'),
    total: $t('Всего RUB'),
    same: $t('Совпадает'),
    different: $t('Расхождение'),
    broker_only: $t('Только у брокера'),
    node_only: $t('Только в узле'),
    ambiguous: $t('Неоднозначный ID'),
    unverified: $t('Нет подтверждения'),
    price: $t('Цена'),
    side: $t('Сторона'),
    quantity: $t('Количество'),
    filled: $t('Исполнено'),
    instrument: $t('Инструмент'),
    status: $t('Статус'),
  }
  function signed(value: string) {
    return value.startsWith('-') ? value : '+' + value
  }
  $: others = c.rows.filter((r: any) => r.other_instrument)
  $: issues = c.rows.filter((r: any) => r.result !== 'same' && !r.other_instrument)
  $: rows = [...issues, ...c.rows.filter((r: any) => r.result === 'same'), ...others]
  const brokerStatus: Record<string, string> = {
    EXECUTION_REPORT_STATUS_NEW: 'ACCEPTED',
    EXECUTION_REPORT_STATUS_PARTIALLYFILL: 'PARTIALLY_FILLED',
  }
  let all = false
</script>

<section class="panel reconciliation">
  <div class="row wrap">
    <ListChecks class="teal" size={20} />
    <h2>{$t('Сверка заявок')} · {c.symbol}</h2>
    <span class="tag" class:red={c.mode === 'Live'}>{c.mode}</span>
    <span>{account}</span>
    <button type="button" class="icon" aria-label={$t('Обновить заявки')} on:click={refresh}>
      <RefreshCw size={17} />
    </button>
  </div>
  <p>
    {$t('Брокер')} · {$format.clock(snapshot.started)}–{$format.clock(snapshot.observed)} · {$t('Узел')} ·
    {c.updated ? $format.date(c.updated) + ' ' + $format.clock(c.updated) : '—'}
    {$t('МСК')}
  </p>
  {#if stale}<p class="warning">
      {$t('Снимок устарел или узел не на связи. Проверьте данные у брокера.')}
    </p>{/if}
  {#if !c.available}<p class="warning">{$t('Список заявок недоступен')}</p>{/if}
  {#if !c.consistent}<p class="warning">{$t('Журнал узла неполный. Обновите сверку.')}</p>{/if}
  <div class="summary">
    <div>
      <small>{$t('Позиция робота')} / {$t('Счёт')} · {$t('шт.')}</small>
      <b>{c.units ?? '—'} / {c.held ?? '—'}</b>
      {#if c.position === 'different' && c.position_delta}<small class="red">
          Δ {$format.decimal(signed(c.position_delta))}
          {$t('шт.')}
        </small>{/if}
      <span class:red={c.position === 'different'}>{labels[c.position]}</span>
    </div>
    <div>
      <small>{$t('Требуют проверки')}</small><b class:red={!!issues.length}>
        {issues.length} / {rows.length - others.length}
      </b>
    </div>
    {#if c.lot}<div><small>{$t('Бумаг в лоте')}</small><b>{c.lot}</b></div>{/if}
  </div>
  {#if others.length}<small class="other-count">
      {$t('Заявки по другим инструментам')} · {others.length}
    </small>{/if}
  {#if c.position === 'different' || c.wallet?.rows.some((r: any) => r.result === 'different')}
    <small>Δ · {$t('Брокер минус узел')}</small>
  {/if}
  {#if c.wallet}
    <div class="wallet">
      <div class="row wrap">
        <b>{$t('Денежные остатки')} · RUB</b>
        <span class:red={c.wallet.result !== 'same'} class:teal={!stale && c.wallet.result === 'same'}>
          {labels[c.wallet.result]}
        </span>
      </div>
      <table>
        <thead><tr><th></th><th>{$t('Узел')}</th><th>{$t('Брокер')}</th></tr></thead>
        <tbody>
          {#each c.wallet.rows as row}
            <tr class:red={row.result !== 'same'}>
              <th scope="row">{labels[row.field]}</th>
              <td>{$format.price(row.local)}</td><td>
                {$format.price(row.broker)}
                {#if row.result === 'different' && row.delta}
                  <small class="red">
                    Δ {row.delta.startsWith('-') ? '' : '+'}{$format.price(row.delta)}
                  </small>
                {/if}
              </td>
            </tr>
          {/each}
        </tbody>
      </table>
      {#if c.wallet.result === 'unverified'}<small>
          {$t('Нужны полные данные узла и один рублёвый остаток у брокера.')}
        </small>{/if}
    </div>
  {/if}
  {#if c.available && c.consistent && !rows.length}<p>{$t('Активных заявок нет')}</p>{/if}
  {#each all ? rows : rows.slice(0, 4) as r}
    <article>
      <div>
        {#if r.other_instrument}<small>{$t('Другой инструмент')}</small>{/if}
        <strong
          class:outside={r.other_instrument}
          class:red={r.result === 'different'}
          class:teal={r.result === 'same' && !stale && c.consistent}
        >
          {labels[r.result]}
        </strong>
        <span>{[...r.differences, ...r.missing].map((k: string) => labels[k]).join(' · ')}</span>
        <small>{$t('ID брокера')} · {r.venue || '—'}</small>
        {#if r.client}<small>Client ID · {r.client}</small>{/if}
        {#if r.instrument && (!r.local || r.differences.includes('instrument'))}<small>
            {r.instrument}
          </small>{/if}
      </div>
      {#each ['local', 'broker'] as src}
        {@const o = r[src]}
        <div>
          <small>{src === 'local' ? $t('Узел') : $t('Брокер')}</small>
          {#if o}
            <b>
              {o.side === 'BUY' ? $t('Покупка') : o.side === 'SELL' ? $t('Продажа') : '—'} · {o.price
                ? $format.price(o.price)
                : '—'} ₽
            </b>
            <small class:red={r.differences.includes('filled') || r.differences.includes('quantity')}>
              {$t('Исполнено')} · {o.filled_shares ?? o.filled ?? '—'} / {o.shares ?? o.qty ?? '—'}
              {src === 'local' || o.shares ? $t('шт.') : $t('лот.')}
            </small>
            {#if o.shares}<small>{o.filled ?? '—'} / {o.qty} {$t('лот.')}</small>{/if}
            <small title={o.status}>
              {$t(statuses[brokerStatus[o.status] || o.status] || o.status || '—')}
            </small>
          {:else}—{/if}
        </div>
      {/each}
    </article>
  {/each}
  {#if rows.length > 4}<button type="button" on:click={() => (all = !all)}>
      {all ? $t('Свернуть') : $t('Показать все')} · {rows.length}
    </button>{/if}
  <small>
    {$t(
      'Сверка по ID активных заявок. Снимки получены в разное время. Позиция счёта включает сделки вне робота.',
    )}
  </small>
</section>

<style>
  .wallet {
    border-top: 1px solid var(--line);
    padding: 14px 0;
  }
  .wallet .row {
    justify-content: space-between;
  }
  .wallet table {
    width: 100%;
    table-layout: fixed;
    border-collapse: collapse;
    font-variant-numeric: tabular-nums;
    margin-top: 6px;
    font-size: 13px;
  }
  .wallet th,
  .wallet td {
    text-align: right;
    padding: 6px 2px;
  }
  .wallet th {
    font-weight: 500;
  }
  .wallet th:first-child {
    text-align: left;
    width: 32%;
  }
  @media (max-width: 480px) {
    .wallet table {
      font-size: 12px;
    }
  }
  .reconciliation {
    overflow-wrap: anywhere;
  }
  .summary,
  article {
    display: grid;
    grid-template-columns: 1.6fr 1fr 1fr;
    gap: 14px;
    padding: 14px 0;
    border-top: 1px solid var(--line);
    align-items: start;
  }
  small {
    display: block;
    color: var(--muted);
    margin: 5px 0;
    line-height: 1.4;
  }
  .summary b {
    font: 500 17px var(--mono);
    margin-right: 8px;
  }
  strong {
    color: #eec274;
    display: block;
    margin-bottom: 4px;
  }
  strong.outside {
    color: var(--muted);
  }
  article b {
    font-weight: 550;
  }
  @media (max-width: 680px) {
    .summary,
    article {
      grid-template-columns: 1fr 1fr;
      gap: 8px;
    }
    .summary > div:first-child,
    article > div:first-child {
      grid-column: span 2;
    }
  }
</style>
