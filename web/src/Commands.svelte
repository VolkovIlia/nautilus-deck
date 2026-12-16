<script lang="ts">
  import { onMount } from 'svelte'
  import { ArrowLeft, ArrowRight, Download, RefreshCw, Search, Terminal } from '@lucide/svelte'
  import { commandReason, t, format, message } from './i18n'
  import { executionLabel } from './scope'
  import { statuses } from './orders'
  export let api: any
  export let actions: any
  export let download: any
  export let initial = ''
  let input = initial,
    search = initial,
    pages = [0],
    rows: any[] = [],
    before = 0,
    request = 0,
    error = '',
    busy = false,
    expanded = ''
  const digits = (raw: string) => Math.min(9, Math.max(2, String(raw).split('.')[1]?.length || 0))
  let stages: Record<string, string>
  $: stages = {
    pending: $t('Ждём ответа'),
    received: $t('Узел получил'),
    processed: $t('Обработана узлом'),
    blocked: $t('Отклонена узлом'),
    unsent: $t('Не отправлена'),
    unknown: $t('Результат неизвестен'),
  }
  async function refresh(reset = false) {
    const stamp = ++request
    if (reset) {
      rows = []
      before = 0
      expanded = ''
    }
    busy = true
    try {
      const data = await api('commands?' + new URLSearchParams({ search, before: String(pages.at(-1)) }))
      if (data && stamp === request) {
        rows = data.rows
        before = data.before
        error = ''
      }
    } catch (e) {
      if (stamp === request) error = String(e)
    } finally {
      if (stamp === request) busy = false
    }
  }
  function filter(value: string) {
    search = input = value.trim()
    pages = [0]
    refresh(true)
  }
  onMount(() => {
    refresh()
    const timer = setInterval(() => {
      if (!document.hidden && !busy) refresh()
    }, 4000)
    return () => {
      request++
      clearInterval(timer)
    }
  })
</script>

<section class="panel commands">
  <div class="row wrap">
    <Terminal size={19} class="teal" />
    <h2>{$t('Команды узлов')}</h2>
    <button class="icon" disabled={busy} aria-label={$t('Обновить команды')} on:click={() => refresh()}>
      <RefreshCw size={16} />
    </button>
    <button disabled={!rows.length} on:click={() => download(rows, 'commands')}>
      <Download size={15} /> JSON
    </button>
  </div>
  <p>
    {$t('Ответ узла подтверждает обработку команды. Исполнение смотрите в последнем снимке заявки.')}
  </p>
  <form on:submit|preventDefault={() => filter(input)} class="row">
    <input
      maxlength="120"
      type="search"
      bind:value={input}
      placeholder={$t('ID команды, запуска или Client ID')}
    />
    <button aria-label={$t('Найти команду')}><Search size={16} /></button>
    {#if search}<button type="button" on:click={() => filter('')}>{$t('Все')}</button>{/if}
  </form>
  {#if error}<p class="warning">{$message(error)}</p>{/if}
  {#each rows as row (row.id)}
    <article>
      <button
        class="command"
        aria-expanded={expanded === row.id}
        on:click={() => (expanded = expanded === row.id ? '' : row.id)}
      >
        <span>
          <b>
            {row.symbol} · {row.op === 'cancel' && row.order ? $t('Отменить заявку') : actions[row.op]}
          </b><small>
            {executionLabel(row, $t)} · {$format.clock(row.at)}
          </small>
        </span>
        <span
          class:red={['unknown', 'blocked', 'unsent'].includes(row.stage)}
          class:teal={row.stage === 'processed'}
        >
          {stages[row.stage]}
        </span>
        <span>
          {#if row.price}{row.qty ? row.qty + ' × ' : ''}{$format.num(row.price, digits(row.price))} ₽{/if}
          {#each row.orders.slice(0, 1) as o}
            <small>
              {o.status ? $t(statuses[o.status] || o.status) : $t('Нет подтверждения')}
              {o.qty ? o.filled + ' / ' + o.qty : ''}
            </small>
          {/each}
          {#if row.orders.length > 1}<small>{$t('Заявки ·')} {row.orders.length}</small>{/if}
        </span>
      </button>
      {#if row.stage === 'unknown'}<p class="warning">
          {$t('Не повторяйте команду до проверки состояния узла и заявок.')}
        </p>{/if}
      {#if expanded === row.id}
        <div class="details">
          <strong>{$format.date(row.at)} · {$t('МСК')}</strong>
          <div>
            {$t('Запрос')} · {$format.clock(row.at)} → {$t('Узел получил')} · {row.received
              ? $format.clock(row.received)
              : '—'} → {$t('Ответ')} · {row.completed && row.received
              ? $format.clock(row.completed)
              : '—'}
          </div>
          {#if row.reason}<span class="red">{$commandReason(row.reason)}</span>{/if}
          <div>{$t('Команда')} · {row.id}</div>
          <div>{$t('Запуск')} · {row.run}</div>
          {#if row.order && !row.orders.length}<div>Client ID · {row.order}</div>{/if}
          {#each row.orders as o}
            <div class="order">
              <b>
                {o.status ? $t(statuses[o.status] || o.status) : $t('Нет подтверждения')}
                {o.qty
                  ? ' · ' +
                    o.filled +
                    ' / ' +
                    o.qty +
                    ' · ' +
                    $format.num(o.price, digits(o.price)) +
                    ' ₽'
                  : ''}
              </b>
              {#if o.updated}<small>
                  {$format.date(+o.updated / 1e9)} · {$format.clock(+o.updated / 1e9)}
                  {$t('МСК')}
                </small>{/if}
              <div>Client ID · {o.id}</div>
              {#if o.venue_id}<div>{$t('ID брокера')} · {o.venue_id}</div>{/if}
              <button on:click={() => filter(o.id)}>{$t('История команд заявки')}</button>
            </div>
          {/each}
        </div>
      {/if}
    </article>
  {:else}<p>{busy ? $t('Подождите…') : $t('Команд нет')}</p>{/each}
  {#if pages.length > 1 || before}
    <div class="row">
      <button
        disabled={pages.length === 1}
        on:click={() => {
          pages = pages.slice(0, -1)
          refresh(true)
        }}
        aria-label={$t('Новые команды')}
      >
        <ArrowLeft size={16} />
      </button>
      {$t('Страница')}
      {pages.length}
      <button
        disabled={!before}
        on:click={() => {
          pages = [...pages, before]
          refresh(true)
        }}
        aria-label={$t('Ранние команды')}
      >
        <ArrowRight size={16} />
      </button>
    </div>
  {/if}
</section>

<style>
  .commands {
    overflow-wrap: anywhere;
  }
  .commands input {
    margin: 0;
    min-width: 0;
  }
  form {
    margin: 14px 0;
  }
  article {
    border-top: 1px solid var(--line);
    padding: 4px 0;
  }
  .command {
    width: 100%;
    display: grid;
    grid-template-columns: 1.1fr 1fr 1fr;
    white-space: normal;
    text-align: left;
    background: transparent;
    border: 0;
    padding: 12px 6px;
  }
  .command span:last-child {
    text-align: right;
  }
  small {
    display: block;
    color: var(--muted);
    margin: 5px 0;
    font: 12px var(--mono);
  }
  .details {
    background: var(--bg);
    padding: 16px;
    border-radius: 8px;
    display: grid;
    gap: 8px;
    font-size: 13px;
    color: #c0c3cd;
  }
  .order {
    border-top: 1px solid var(--line);
    padding-top: 10px;
    line-height: 1.65;
  }
  .order button {
    margin-top: 8px;
  }
  @media (max-width: 680px) {
    .command {
      grid-template-columns: 1fr 1fr;
    }
    .command span:nth-child(2) {
      text-align: right;
    }
    .command span:last-child {
      grid-column: span 2;
      text-align: left;
    }
    .details {
      padding: 10px;
      display: block;
      line-height: 1.7;
    }
  }
</style>
