<script lang="ts">
  import { onMount } from 'svelte'
  import { t, message, format } from './i18n'
  import { statuses } from './orders'
  import Orders from './Orders.svelte'
  export let api: any
  export let download: any
  export let scope: string
  export let strategy: { id: string; name: string; version: number } | null
  let revision: number | undefined
  let input = '',
    submitted = '',
    origin = strategy ? 'robot' : '',
    mode = '',
    rows: any[] = [],
    cursors = [0],
    before = 0,
    busy = false,
    error = '',
    version = 0
  const run = scope.startsWith('run:') ? scope.slice(4) : ''
  const account = scope === 'all' || run ? '' : scope.slice(scope.indexOf(':') + 1)
  if (account) mode = scope.split(':')[0]
  let symbol = '',
    side = '',
    status = '',
    start = '',
    end = '',
    executed = false
  $: filters = { symbol: symbol.trim().toUpperCase(), side, status, start, end, executed, revision }
  $: activeCount = Object.values(filters).filter(Boolean).length
  $: query = JSON.stringify([input.trim(), filters])
  $: calendar = new Intl.DateTimeFormat($format.locale, {
    timeZone: 'UTC',
    day: 'numeric',
    month: 'short',
    year: 'numeric',
  })
  function day(value: string, formatter: Intl.DateTimeFormat) {
    const stamp = Date.parse(value + 'T00:00:00Z')
    return Number.isFinite(stamp) ? formatter.format(stamp) : '…'
  }
  $: description = [
    revision != null && 'v' + revision,
    filters.symbol,
    side && $t(side === 'BUY' ? 'Покупка' : 'Продажа'),
    status && $t(statuses[status]),
    executed && $t('Есть исполнения'),
    (start || end) && day(start, calendar) + ' – ' + day(end, calendar) + ' MSK',
  ]
    .filter(Boolean)
    .join(' · ')
  function clearFilters() {
    symbol = side = status = start = end = ''
    executed = false
    revision = undefined
  }
  async function load(page = [0]) {
    if (busy) return
    busy = true
    error = ''
    rows = []
    before = 0
    submitted = query
    const params = new URLSearchParams({
      ...(strategy ? { strategy: strategy.id } : {}),
      ...(revision != null ? { strategy_version: String(revision) } : {}),
      run,
      account,
      mode,
      origin,
      search: input.trim(),
      symbol: filters.symbol,
      side,
      status,
      executed: String(executed),
      ...(start ? { start } : {}),
      ...(end ? { end } : {}),
      before: String(page.at(-1)),
    })
    try {
      const data = await api('order-archive?' + params)
      if (!data) return
      rows = data.rows
      before = data.before
      cursors = page
      version++
    } catch (e) {
      error = String(e)
    } finally {
      busy = false
    }
  }
  onMount(() => {
    void load()
  })
</script>

<div class="order-archive">
  <h2>{$t('Архив заявок')}</h2>
  {#if strategy}
    <p>{strategy.name} · {revision != null ? 'v' + revision : $t('Все версии')}</p>
  {:else}
    <p>{run ? $t('Запуск') + ' · ' + run : account ? mode + ' · ' + account : $t('Все узлы')}</p>
  {/if}
  <p>
    {$t(
      'Снимки при изменении заявки. Текущий статус проверяйте у брокера. Счётчики относятся к странице.',
    )}
  </p>
  <details class="filter">
    <summary>
      {$t('Фильтры заявок')}
      {#if activeCount}<span>· {description}</span>{/if}
    </summary>
    <div class="more">
      {#if strategy}
        <label>
          {$t('Версия стратегии')}
          <input
            type="number"
            min="1"
            max={strategy.version}
            placeholder={$t('Все версии')}
            disabled={busy}
            bind:value={revision}
          />
        </label>
      {/if}
      <label>
        {$t('Тикер')}<input
          maxlength="32"
          placeholder="SBER"
          disabled={busy}
          bind:value={symbol}
          on:keydown={(e) => {
            if (e.key === 'Enter') {
              e.preventDefault()
              load()
            }
          }}
        />
      </label>
      <label>
        {$t('Сторона')}<select aria-label={$t('Сторона')} disabled={busy} bind:value={side}>
          <option value="">{$t('Обе стороны')}</option>
          <option value="BUY">{$t('Покупка')}</option><option value="SELL">{$t('Продажа')}</option>
        </select>
      </label>
      <label>
        {$t('Статус заявки')}<select
          aria-label={$t('Статус заявки')}
          disabled={busy}
          bind:value={status}
        >
          <option value="">{$t('Все статусы')}</option>
          {#each Object.entries(statuses) as [key, title]}<option value={key}>{$t(title)}</option>{/each}
        </select>
      </label>
      <label>{$t('Создана с · МСК')}<input type="date" disabled={busy} bind:value={start} /></label>
      <label>{$t('По дату · МСК')}<input type="date" disabled={busy} bind:value={end} /></label>
      <label class="executed">
        <input type="checkbox" disabled={busy} bind:checked={executed} />{$t('Есть исполнения')}
      </label>
      <button type="button" disabled={busy || !activeCount} on:click={clearFilters}>
        {$t('Сбросить фильтры')}
      </button>
    </div>
  </details>
  <div class="tools">
    <input
      type="search"
      maxlength="256"
      placeholder={$t('ID заявки, биржевой ID или запуск')}
      aria-label={$t('Поиск в архиве заявок')}
      disabled={busy}
      bind:value={input}
      on:keydown={(e) => {
        if (e.key === 'Enter') {
          e.preventDefault()
          load()
        }
      }}
    />
    {#if !account && !run}
      <select
        aria-label={$t('Режим')}
        disabled={busy}
        bind:value={mode}
        on:change={(e) => {
          mode = e.currentTarget.value
          load()
        }}
      >
        <option value="">{$t('Все режимы')}</option>
        {#each ['Live', 'Sandbox', 'Training', 'Paper', 'Shadow'] as item}<option value={item}>
            {item === 'Training' ? $t('Тренажёр') : item}
          </option>{/each}
      </select>
    {/if}
    <select
      aria-label={$t('Источник')}
      disabled={busy}
      bind:value={origin}
      on:change={(e) => {
        origin = e.currentTarget.value
        load()
      }}
    >
      <option value="">{$t('Все источники')}</option>
      <option value="robot">{$t('Робот')}</option>
      <option value="manual">{$t('Вручную')}</option>
      <option value="unknown">{$t('Источник неизвестен')}</option>
    </select>
    <button type="button" class="primary" disabled={busy} on:click={() => load()}>{$t('Найти')}</button>
    <button
      type="button"
      disabled={busy || !rows.length || submitted !== query}
      on:click={() => download(rows, 'orders')}
    >
      JSON
    </button>
  </div>
  {#if busy}<p role="status">{$t('Подождите…')}</p>
  {:else if submitted !== query}<p>{$t('Нажмите «Найти», чтобы применить фильтры.')}</p>
  {:else if error}<p class="red">{$message(error)}</p>
  {:else if rows.length}
    {#if before || cursors.length > 1}
      <div class="row wrap">
        <button
          type="button"
          disabled={cursors.length === 1}
          on:click={() => load(cursors.slice(0, -1))}
        >
          {$t('Новые заявки')}
        </button>
        <span>{$t('Страница')} {cursors.length}</span>
        <button type="button" disabled={!before} on:click={() => load([...cursors, before])}>
          {$t('Ранние заявки')}
        </button>
      </div>
    {/if}
    {#key version}<Orders {api} runs={rows} historical archived />{/key}
  {:else}<p>{$t('В архиве нет подходящих снимков заявок.')}</p>{/if}
</div>

<style>
  .order-archive {
    min-width: 0;
    overflow-wrap: anywhere;
  }
  .filter {
    margin: 12px 0;
  }
  summary {
    cursor: pointer;
    color: #00dbc1;
    padding: 6px 0;
  }
  summary span {
    color: #c4c6cf;
  }
  .more {
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(min(158px, 100%), 1fr));
    gap: 10px;
    align-items: end;
    margin: 10px 0 16px;
  }
  .more label {
    min-width: 0;
    display: grid;
    gap: 5px;
  }
  .more input:not([type='checkbox']),
  .more select {
    width: 100%;
    min-width: 0;
  }
  .more .executed {
    display: flex;
    align-items: center;
    min-height: 38px;
    gap: 8px;
  }
  @media (min-width: 1150px) {
    .more {
      grid-template-columns: 0.65fr 0.9fr 1.15fr 1fr 1fr auto auto;
    }
  }
  .tools {
    display: grid;
    grid-template-columns: minmax(210px, 1fr) repeat(4, auto);
    gap: 8px;
    margin-bottom: 12px;
  }
  .tools > * {
    min-width: 0;
  }
  @media (max-width: 850px) {
    .tools {
      grid-template-columns: repeat(2, minmax(0, 1fr));
    }
    .tools input {
      grid-column: 1/-1;
    }
  }
</style>
