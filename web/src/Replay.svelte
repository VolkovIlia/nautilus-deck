<script lang="ts">
  import { onMount } from 'svelte'
  import { t, format, message } from './i18n'
  import { reason, signal, submitted, linkedOrder } from './evaluation'
  import { statuses } from './orders'
  import Orders from './Orders.svelte'
  export let api: any
  export let run: any
  let filter = 'all',
    cursor = 0,
    records: any[] = [],
    ends: number[] = [],
    before = 0,
    generation = '',
    damaged = 0,
    busy = false,
    error = ''
  let card: any = null,
    cardError = '',
    opening = false,
    request = 0
  $: raw = filter === 'events'
  $: event = records[cursor]
  $: item = event?.evaluation
  $: order = linkedOrder(run, item)
  $: resetCard(event)
  $: visibleCard = card && order ? { ...run, order_log: [order] } : card
  function resetCard(_event: any) {
    request++
    opening = false
    card = null
    cardError = ''
  }
  async function showOrder() {
    if (order) {
      card = { ...run, order_log: [order] }
      return
    }
    const token = ++request
    opening = true
    cardError = ''
    try {
      const data = await api(
        'order-archive?' + new URLSearchParams({ run: run.id, origin: 'robot', client_id: item.order }),
      )
      if (token !== request || !data) return
      card = data.rows.find((row: any) => row.id === run.id && linkedOrder(row, item))
      if (!card) cardError = 'Снимок этой заявки недоступен.'
    } catch (e) {
      if (token === request) cardError = String(e)
    } finally {
      if (token === request) opening = false
    }
  }
  async function load(kind: string, offsets: number[] = []) {
    if (busy) return
    busy = true
    error = ''
    records = []
    filter = kind
    try {
      const params = new URLSearchParams({
        run: run.id,
        kind,
        before: String(offsets.at(-1) || 0),
        generation: offsets.length ? generation : '',
      })
      const data = await api('replay?' + params)
      if (!data) return
      records = data.records
      cursor = Math.max(0, records.length - 1)
      generation = data.generation
      before = data.before
      damaged = data.damaged
      ends = [...offsets.slice(0, -1), data.end]
    } catch (e) {
      error = String(e)
    } finally {
      busy = false
    }
  }
  onMount(() => {
    void load('all')
  })
</script>

<section class="replay">
  <div class="filters">
    <select
      aria-label={$t('Решения')}
      disabled={busy}
      value={filter}
      on:change={(e) => load(e.currentTarget.value)}
    >
      <option value="all">{$t('Все решения')}</option>
      <option value="skip">{$t('Без новой заявки')}</option>
      <option value="orders">{$t('Отправка заявки')}</option>
      <option value="events">{$t('Все события')}</option>
    </select>
    <button type="button" disabled={busy} on:click={() => load(filter)}>{$t('Обновить')}</button>
  </div>
  {#if busy}<small>{$t('Загрузка…')}</small>
  {:else if error}<p class="red">{$message(error)}</p>
  {:else}
    {#if before || ends.length > 1}
      <div class="paging">
        <button type="button" disabled={!before} on:click={() => load(filter, [...ends, before])}>
          {$t('Раньше')}
        </button>
        <small>{$t('Страница')} {ends.length}</small>
        <button
          type="button"
          disabled={ends.length === 1}
          on:click={() => load(filter, ends.slice(0, -1))}
        >
          {$t('Позже')}
        </button>
      </div>
    {/if}
    {#if damaged}<p class="warning">{$t('Пропущено повреждённых записей')} · {damaged}</p>{/if}
    {#if event}
      <div class="controls">
        <button type="button" aria-label={$t('Назад')} disabled={!cursor} on:click={() => cursor--}>
          ←
        </button>
        <span>
          {$format.date(event.time)} · {$format.clock(event.time)} MSK<br />{cursor + 1}
          {$t('из')}
          {records.length}
        </span>
        <button
          type="button"
          aria-label={$t('Вперёд')}
          disabled={cursor === records.length - 1}
          on:click={() => cursor++}
        >
          →
        </button>
      </div>
      <input
        aria-label={$t('Событие')}
        type="range"
        min="0"
        max={records.length - 1}
        bind:value={cursor}
      />
      {#if raw}<pre>{JSON.stringify(event, null, 2)}</pre>
      {:else}
        <article>
          <small>{signal(item, $t)}</small>
          <h3 class:teal={item.reason === 'submitted'}>{reason(item, $t)}</h3>
          {#if item.reason === 'submitted'}<strong>
              {submitted(item, $t)}
              {#if item.price}
                · {$format.decimal(item.price)}{/if}
            </strong>{/if}
          {#if item.order}<code>{item.order}</code>{/if}
          {#if order}<div class="pair">
              {$t('Статус заявки')}<span>
                {$t(statuses[order.status] || order.status)} · {order.filled} / {order.qty}
              </span>
            </div>{/if}
          {#if item.reason === 'submitted'}
            <button
              type="button"
              disabled={opening}
              on:click={() => (card ? (card = null) : showOrder())}
            >
              {card ? $t('Скрыть заявку') : $t('Показать заявку')}
            </button>
            {#if cardError}<small class="red">{$message(cardError)}</small>{/if}
          {/if}
        </article>
        {#if card}<Orders {api} runs={[visibleCard]} historical archived={!!visibleCard.observed} />{/if}
        <div class="grid">
          {#each [[$t('Закрытие свечи'), $format.decimal(item.close)], [$t('Объём свечи'), $format.decimal(item.volume)], ['EMA ' + item.fast, $format.num(item.ema_fast, 4)], ['EMA ' + item.slow, $format.num(item.ema_slow, 4)], ['RSI', $format.num(item.rsi)], [$t('Верхняя граница'), $format.num(item.upper, 4)], [$t('Условие входа'), $t(item.enter ? 'Да' : 'Нет')], [$t('Условие выхода'), $t(item.exit ? 'Да' : 'Нет')], [$t('Свободно'), $format.decimal(item.cash)], [$t('Позиция'), $format.decimal(item.units)]] as row}
            <div><small>{row[0]}</small><b>{row[1]}</b></div>
          {/each}
        </div>
      {/if}
    {:else}<p>{$t('Нет событий в выборке')}</p>{/if}
    {#if !event && !raw}
      <button type="button" on:click={() => load('events')}>{$t('Все события')}</button>
    {/if}
  {/if}
</section>

<style>
  .filters,
  .paging {
    display: flex;
    align-items: center;
    gap: 8px;
    justify-content: space-between;
  }
  .filters select {
    min-width: 0;
    flex: 1;
  }
  .filters button,
  .paging button {
    min-height: 42px;
  }

  .replay {
    display: grid;
    grid-template-columns: minmax(0, 1fr);
    gap: 10px;
    padding-block: 12px;
    overflow-wrap: anywhere;
  }
  .controls {
    display: flex;
    justify-content: space-between;
    align-items: center;
    text-align: center;
    font-size: 12px;
    line-height: 1.55;
  }
  .controls button {
    min-width: 44px;
    font-size: 18px;
  }
  article {
    background: #101f24;
    border-left: 3px solid #41d8c6;
    padding: 14px;
    display: grid;
    gap: 6px;
    border-radius: 4px;
  }
  h3 {
    margin: 0;
    font-size: 16px;
  }
  .grid {
    display: grid;
    grid-template-columns: repeat(2, minmax(0, 1fr));
    gap: 1px;
    background: #233138;
  }
  .grid div {
    padding: 9px 12px;
    background: #10181d;
    display: grid;
    gap: 4px;
  }
  small,
  code {
    color: #a1b4be;
    font-size: 12px;
  }
  b,
  strong {
    font:
      500 14px 'IBM Plex Mono',
      monospace;
  }
  input {
    margin: 0;
    width: 100%;
    accent-color: #41d8c6;
  }
</style>
