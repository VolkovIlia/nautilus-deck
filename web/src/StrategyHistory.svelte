<script lang="ts">
  import { onMount } from 'svelte'
  import { format, message, t } from './i18n'
  export let api: (url: string) => Promise<any>
  export let original: any
  export let stale: boolean
  export let signals: Record<string, string>
  export let rules: Record<string, string>
  export let copy: (s: any) => void
  export let restore: number
  export let busy: boolean
  let page: any
  let loading = true,
    failure = '',
    selected: any = null,
    confirmed = false
  let cursors = [0]
  async function load(list: number[]) {
    loading = true
    confirmed = false
    failure = ''
    selected = null
    try {
      page = await api(
        'strategy-versions?' +
          new URLSearchParams({ strategy: original.id, before: String(list[list.length - 1]) }),
      )
      cursors = list
      selected = page.rows.find((row: any) => row.version < original.version) || null
    } catch (error) {
      failure = String(error)
    } finally {
      loading = false
    }
  }
  onMount(() => {
    void load(cursors)
  })
  $: invalid = stale || (!!page && page.current !== original.version)
  $: hash = selected?.module_hash || selected?.tested?.code
  $: unverified = selected?.plugin && !hash
  $: restore = !loading && !invalid && !failure && confirmed && !unverified ? selected?.version || 0 : 0
  $: fields = [
    ['name', $t('Название')],
    ['symbol', $t('Тикер')],
    ['signal', $t('Сигнал')],
    ['fast', $t('Быстрый период')],
    ['slow', $t('Медленный период')],
    ['entry', $t('Вход')],
    ['exit', $t('Выход')],
    ['allocation', $t('Доля средств, %')],
    ['ticks', $t('Отступ цены, тиков')],
    ['plugin', 'Python'],
    ['module_hash', 'SHA-256'],
    ['tested', $t('Бэктест')],
  ]
  function display(s: any, key: string, signals: Record<string, string>, rules: Record<string, string>) {
    if (key === 'signal') return signals[s.signal]
    if (key === 'entry' || key === 'exit') return s.plugin ? 'Python' : rules[s[key] || '']
    if (key === 'allocation') return s.allocation ?? 80
    if (key === 'tested') return s.tested?.run?.slice(0, 8) || '—'
    if (key === 'module_hash') return s.module_hash || s.tested?.code || '—'
    return s[key] ?? ''
  }
</script>

<section class="versions">
  <h2>{$t('История версий')}</h2>
  <p>{original.name} · {original.symbol} · v{original.version}</p>
  {#if invalid}
    <p class="warning">{$t('Версия стратегии изменилась. Откройте настройки заново.')}</p>
  {:else if loading}<p>{$t('Подождите…')}</p>
  {:else if failure}
    <p class="warning">{$message(failure)}</p>
    <button type="button" on:click={() => load(cursors)}>{$t('Обновить')}</button>
  {:else if page}
    <div class="row wrap">
      {#each page.rows as s}
        {#if s.version < original.version}
          <button
            type="button"
            class:chosen={selected?.version === s.version}
            disabled={busy}
            on:click={() => {
              selected = s
              confirmed = false
            }}
          >
            v{s.version}
          </button>
        {/if}
      {/each}
      {#if page.next}<button
          type="button"
          disabled={busy}
          on:click={() => load([...cursors, page.next])}
        >
          {$t('Раньше')}
        </button>{/if}
      {#if cursors.length > 1}<button
          type="button"
          disabled={busy}
          on:click={() => load(cursors.slice(0, -1))}
        >
          {$t('Позже')}
        </button>{/if}
    </div>
    {#if page.missing}<p>{$t('Снимок версии недоступен')} · {page.missing}</p>{/if}
    {#if selected}
      <p>
        v{selected.version}
        {#if selected.saved_at}
          · {$format.date(selected.saved_at)} {$format.clock(selected.saved_at)} MSK{/if}
        {#if selected.restored_from}
          · {$t('На основе')} v{selected.restored_from}{/if}
      </p>
      <div class="diff">
        <strong>{$t('Параметр')}</strong><strong>{$t('Сейчас')} · v{original.version}</strong><strong>
          {$t('Выбор')} · v{selected.version}
        </strong>
        {#each fields as [key, title]}
          {@const a = display(original, key, signals, rules)}
          {@const b = display(selected, key, signals, rules)}
          {#if (key !== 'plugin' || a || b) && (key !== 'module_hash' || original.plugin || selected.plugin)}
            <span>{title}</span>
            <div>{a === '' ? '—' : a}</div>
            <div class:teal={a !== b}>{b === '' ? '—' : b}</div>
          {/if}
        {/each}
      </div>
      {#if selected.tested}<p>
          {$format.period(selected.tested.window)} · {selected.tested.venue}
          {#if selected.tested.synthetic}
            · {$t('Синтетические котировки')}{/if}
        </p>{/if}
      <button class="wide center" type="button" disabled={busy} on:click={() => copy(selected)}>
        {$t('Создать из этой версии')}
      </button>
      {#if unverified}
        <p class="warning">
          {$t('У этой версии нет контрольной суммы модуля. Создайте копию и повторите тест.')}
        </p>
      {:else}
        <p>{$t('Работающие узлы сохранят свои параметры. Новый запуск выполняется отдельно.')}</p>
        <label class="confirm-version">
          <input type="checkbox" disabled={busy} bind:checked={confirmed} />
          {$t('Сохранить настройки')} v{selected.version}
          {$t('как новую версию')} v{original.version + 1}
        </label>
      {/if}
    {:else if original.version === 1}
      <p>{$t('Предыдущих версий пока нет.')}</p>
    {/if}
  {/if}
</section>

<style>
  .versions {
    overflow-wrap: anywhere;
  }
  .diff {
    display: grid;
    grid-template-columns: 1.12fr 1fr 1fr;
    font-size: 13px;
    line-height: 1.5;
    margin: 12px 0;
  }
  .diff > * {
    border-bottom: 1px solid var(--line);
    padding: 8px 4px;
    min-width: 0;
  }
  .diff span {
    color: var(--muted);
  }
  .diff .teal {
    background: #00cfbe10;
  }
  .confirm-version {
    display: flex;
    align-items: center;
    gap: 10px;
    margin-bottom: 16px;
    color: inherit;
    line-height: 1.5;
  }
  input {
    flex: none;
  }
  .row button {
    min-width: 42px;
  }
</style>
