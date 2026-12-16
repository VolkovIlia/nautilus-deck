<script lang="ts">
  import { t, format, message } from './i18n'
  import { statuses } from './orders'
  import { RefreshCw } from '@lucide/svelte'
  export let api: any
  export let run: any
  export let order: any
  let data: any,
    busy = false,
    error = ''
  let snapshot = '',
    visible = 8
  function evidence(o: any) {
    return JSON.stringify((o.events || []).filter((e: any) => e.kind === 'OrderFilled'))
  }
  async function load() {
    snapshot = evidence(order)
    visible = 8
    busy = true
    error = ''
    data = null
    try {
      data = await api(
        'order-state?' +
          new URLSearchParams({ run: run.id, client_id: order.id, venue: order.venue_id }),
      )
    } catch (e) {
      error = String(e)
    } finally {
      busy = false
    }
  }
  $: changed =
    data &&
    (Object.keys(data.local).some((k) => data.local[k] !== (order[k] ?? null)) ||
      snapshot !== evidence(order))
  $: fills = data?.executions
  let labels: Record<string, string>
  $: labels = {
    same: $t('Совпадает'),
    different: $t('Расхождение'),
    unverified: $t('Нет подтверждения'),
    node_only: $t('Только в узле'),
    broker_only: $t('Только у брокера'),
  }
  $: local = data?.local
  $: broker = data?.broker
  $: fields = data
    ? [
        [
          'status',
          $t('Статус'),
          $t(statuses[local.status] || local.status || '—'),
          $t(statuses[broker.normalized] || broker.status || '—'),
        ],
        [
          'side',
          $t('Сторона'),
          ...[local.side, broker.side].map((s) =>
            s === 'BUY' ? $t('Покупка') : s === 'SELL' ? $t('Продажа') : '—',
          ),
        ],
        ['price', $t('Цена') + ' ₽', $format.price(local.price), $format.price(broker.price)],
        ['quantity', $t('Количество') + ', ' + $t('шт.'), local.qty, broker.shares],
        ['filled', $t('Исполнено') + ', ' + $t('шт.'), local.filled, broker.filled_shares],
        ...(data.local_uid && data.local_uid === data.broker_uid
          ? []
          : [['instrument', 'UID', data.local_uid, data.broker_uid]]),
      ]
    : []
</script>

<div class="broker-order">
  <button type="button" disabled={busy} on:click={load}>
    <RefreshCw size={14} />{busy ? $t('Загрузка…') : $t('Сверить с Т-Банком')}
  </button>
  {#if error}<p class="red">{$message(error)}</p>{/if}
  {#if data}
    <p>
      {run.mode} · {data.account} · {data.venue}<br />{$format.date(data.observed)} · {$format.clock(
        data.observed,
      )}
      {$t('МСК')}
    </p>
    {#if changed}<p class="warning">{$t('Заявка изменилась. Повторите сверку.')}</p>
    {:else}
      <div class="verdict">
        {$t('Параметры заявки')}<strong
          class:teal={data.result === 'same'}
          class:red={data.result === 'different'}
          class:amber={data.result === 'unverified'}
        >
          {labels[data.result]}
        </strong>
      </div>
      <table>
        <thead><tr><th></th><th>{$t('Узел')}</th><th>{$t('Брокер')}</th></tr></thead>
        <tbody>
          {#each fields as [id, label, a, b]}
            <tr class:red={data.differences.includes(id)} class:amber={data.missing.includes(id)}>
              <th scope="row">{label}</th><td>{a ?? '—'}</td><td>{b ?? '—'}</td>
            </tr>
          {/each}
        </tbody>
      </table>
      {#if data.local_uid && data.local_uid === data.broker_uid}<small>UID · {data.local_uid}</small><br
        />{/if}
      {#if fills}
        <section class="broker-fills">
          <div class="verdict">
            {$t('Сделки')} · {fills.rows.length}<strong
              class:teal={fills.result === 'same'}
              class:red={fills.result === 'different'}
              class:amber={fills.result === 'unverified'}
            >
              {labels[fills.result]}
            </strong>
          </div>
          {#if !fills.complete}<p class="amber">
              {$t('Данные сделок неполны или неоднозначны. Проверьте отчёт брокера.')}
            </p>{/if}
          {#if fills.rows.length}
            <table>
              <thead>
                <tr><th>{$t('ID сделки')}</th><th>{$t('Узел')}</th><th>{$t('Брокер')}</th></tr>
              </thead>
              <tbody>
                {#each fills.rows.slice(0, visible) as fill}
                  <tr
                    class:red={fill.result !== 'same' && fill.result !== 'unverified'}
                    class:amber={fill.result === 'unverified'}
                  >
                    <th scope="row">
                      {fill.id}{#if fill.result !== 'same'}<br /><small>
                          {labels[fill.result]}
                        </small>{/if}
                    </th>
                    {#each [fill.local, fill.broker] as value}
                      <td>
                        {#if value}{value.qty}
                          {$t('шт.')}<br />{$format.price(value.price)} ₽{:else}—{/if}
                      </td>
                    {/each}
                  </tr>
                {/each}
              </tbody>
            </table>
            {#if visible < fills.rows.length}<button type="button" on:click={() => (visible += 16)}>
                {$t('Показать ещё')}
              </button>{/if}
          {/if}
          {#if fills.fee}
            <div class="verdict">
              {$t('Итоговая комиссия')}<strong
                class:teal={fills.fee.result === 'same'}
                class:red={fills.fee.result === 'different'}
                class:amber={fills.fee.result === 'unverified'}
              >
                {labels[fills.fee.result]}
              </strong>
            </div>
            <p class="fee">
              <span>{$t('Узел')} · {$format.price(fills.fee.local)} ₽</span><span>
                {$t('Брокер')} · {$format.price(fills.fee.broker)} ₽
              </span>
            </p>
          {/if}
        </section>
      {/if}
      <small>{$t('Снимок на момент запроса. Журнал узла не изменён.')}</small>
    {/if}
  {/if}
</div>

<style>
  .broker-order {
    margin: 12px 0;
    font-size: 12px;
    overflow-wrap: anywhere;
  }
  .verdict,
  .fee {
    display: flex;
    justify-content: space-between;
    gap: 6px;
    flex-wrap: wrap;
  }
  .verdict {
    margin: 12px 0 6px;
    font-weight: 600;
  }
  .broker-fills {
    border-top: 1px solid var(--line);
    margin-top: 10px;
  }
  th small {
    color: inherit;
    font-weight: 400;
  }
  button {
    width: 100%;
  }
  p,
  small,
  th {
    color: var(--muted);
  }
  table {
    table-layout: fixed;
    width: 100%;
    border-collapse: collapse;
    margin: 8px 0;
  }
  th,
  td {
    text-align: right;
    font-size: 12px;
    white-space: normal;
    overflow-wrap: anywhere;
    padding: 6px 2px;
    color: inherit;
  }
  th:first-child {
    text-align: left;
    width: 30%;
  }
</style>
