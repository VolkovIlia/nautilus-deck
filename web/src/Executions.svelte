<script lang="ts">
  import { ChevronDown } from '@lucide/svelte'
  import { t, format } from './i18n'
  import { executions } from './executions'
  export let order: any
  export let run: any
  $: broker = ['Sandbox', 'Live'].includes(run.mode)
  $: currency = run.result?.currency || 'RUB'
  $: unit = currency === 'RUB' ? '₽' : currency
  $: total = executions(order, currency, broker)
  let labels: Record<string, string>
  $: labels = {
    missing: $t('В журнале нет совпадения'),
    conflict: $t('Расхождение с журналом'),
    provisional: $t('Предварительно'),
    unknown: $t('Комиссия неизвестна'),
    final: $t('Итоговая комиссия'),
    simulation: $t('Расчётная комиссия'),
    engine: $t('По данным узла'),
  }
</script>

<details class="executions">
  <summary>
    <div>
      {$t('Сумма сделок')} · {total.rows.length}<b>
        {total.gross ? $format.amount(total.gross) + ' ' + unit : '—'}
      </b>
    </div>
    <div>
      {total.provisional
        ? $t('Предв. комиссия')
        : total.observed
          ? $t('Комиссия узла')
          : $t('Комиссия')}<b>{total.fees ? $format.amount(total.fees) + ' ' + unit : '—'}</b>
    </div>
    <ChevronDown size={16} />
  </summary>
  {#if !total.reliable || total.conflict}
    <p class="amber">{$t('Обнаружено расхождение. Проверьте исполнения и идентификаторы сделок.')}</p>
  {:else if total.cash !== null}
    <p class="net">{$t('С учётом комиссии')} <b>{$format.amount(total.cash)} {unit}</b></p>
  {:else}
    <p class="amber">
      {run.fee_journal === 'unavailable' ? $t('Журнал Т-Банка недоступен.') : ''}
      {$t('Итоговая комиссия не подтверждена. Изменение денег не рассчитано.')}
    </p>
  {/if}
  {#if order.venue_id}<p>{$t('ID заявки на площадке')} <code>{order.venue_id}</code></p>{/if}
  <div class="fills">
    {#each total.rows as row}
      {@const e = row.event}
      <article>
        <div>
          <time>{$format.date(+e.ns / 1e9)} · {$format.clock(+e.ns / 1e9)} {$t('МСК')}</time>
          <b>{$format.decimal(e.last_qty)} × {$format.decimal(e.last_px)} {e.currency || currency}</b>
        </div>
        <div><span>{labels[row.state] || labels.unknown}</span><b>{$format.decimal(row.raw)}</b></div>
        {#if row.state !== 'engine' && row.state !== 'simulation' && e.commission && e.commission !== row.raw}
          <div><span>{$t('Комиссия узла')}</span><b>{$format.decimal(e.commission)}</b></div>
        {/if}
        {#if e.venue_order_id && e.venue_order_id !== order.venue_id}<div>
            {$t('ID заявки на площадке')} <code>{e.venue_order_id}</code>
          </div>{/if}
        <div>{$t('ID сделки')} <code>{e.trade_id || '—'}</code></div>
      </article>
    {/each}
  </div>
</details>

<style>
  .executions {
    margin-top: 14px;
    color: #acaebb;
    font-size: 12px;
    background: #141519;
    border-radius: 7px;
    line-height: 1.55;
    overflow-wrap: anywhere;
  }
  summary {
    display: grid;
    grid-template-columns: 1fr 1fr auto;
    align-items: center;
    gap: 7px;
    cursor: pointer;
    list-style: none;
    padding: 10px 12px;
    font-size: 11px;
  }
  summary::-webkit-details-marker {
    display: none;
  }
  summary b {
    display: block;
    font-size: 13px;
    margin-top: 3px;
  }
  details[open] summary :global(svg) {
    transform: rotate(180deg);
  }
  b,
  code {
    font: 500 12px/1.5 var(--mono);
    color: #e5e6ed;
    user-select: text;
  }
  code {
    font-size: 11px;
    user-select: all;
  }
  p,
  article {
    padding: 9px 12px;
    margin: 0;
    border-top: 1px solid #2e3037;
  }
  article div,
  .net {
    display: flex;
    flex-wrap: wrap;
    justify-content: space-between;
    gap: 2px 6px;
  }
  article div + div {
    margin-top: 5px;
  }
  .fills {
    max-height: 250px;
    overflow: auto;
  }
  .amber {
    color: #f3be62;
  }
</style>
