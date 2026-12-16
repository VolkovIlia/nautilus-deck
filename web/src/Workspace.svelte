<script lang="ts">
  import { t } from './i18n'
  import { executionLabel, robotLabel, accountScope } from './scope'
  export let keys: any[]
  export let providers: any
  export let connection: string
  export let account: string
  export let scope: string
  export let live: any[]
  export let shown: any[]
  export let portfolioOnly: boolean
  export let select: (id: string, account: string) => void
  export let filter: (value: string) => void
  $: choices = keys
    .filter((k) => providers[k.adapter]?.capabilities.includes('Portfolio'))
    .flatMap((k) =>
      k.accounts.map((a: any) => ({ key: k, account: a, value: JSON.stringify([k.id, a.id]) })),
    )
  $: selected = JSON.stringify([connection, account])
  $: broker = accountScope(
    keys.find((k) => k.id === connection),
    account,
  )
  $: missing = scope !== 'all' && scope !== broker && !live.some((r) => 'run:' + r.id === scope)
  function changeAccount(value: string) {
    const row = choices.find((c) => c.value === value)
    if (row) select(row.key.id, row.account.id)
  }
</script>

{#if choices.length || (!portfolioOnly && (live.length || scope !== 'all'))}
  <section class="workspace panel">
    {#if choices.length}
      <label>
        {$t('Счёт портфеля')}
        <select value={selected} on:change={(e) => changeAccount(e.currentTarget.value)}>
          {#if !choices.some((c) => c.value === selected)}<option value={selected} disabled>
              {$t('Выберите счёт')}
            </option>{/if}
          {#each choices as c}
            <option value={c.value}>
              {c.key.env === 'production' ? 'Production' : c.key.env} · {c.key.name} · {c.account.id}{c
                .account.name && c.account.name !== c.account.id
                ? ' · ' + c.account.name
                : ''}
            </option>
          {/each}
        </select>
      </label>
    {/if}
    {#if !portfolioOnly && (live.length || scope !== 'all')}
      <label>
        {$t('Узлы и заявки')}
        <select value={scope} on:change={(e) => filter(e.currentTarget.value)}>
          <option value="all">{$t('Все узлы')} · {live.length}</option>
          {#if broker}<option value={broker}>
              {$t('Только этот счёт')} · {broker.replace(':', ' · ')}
            </option>{/if}
          {#if missing}<option value={scope} disabled>{$t('Выбор больше недоступен')}</option>{/if}
          {#each live as r}
            <option value={'run:' + r.id}>
              {executionLabel(r, $t)} · {robotLabel(r)} · {r.id.slice(0, 8)}
            </option>
          {/each}
        </select>
      </label>
      {#if scope !== 'all'}
        <div class="scope-summary">
          <span>
            {$t('Показано узлов')} <b>{shown.length} / {live.length}</b> · {$t('Активные заявки')}
            <b>{shown.reduce((sum, r) => sum + (r.orders?.length || 0), 0)}</b>
          </span>
          <button type="button" on:click={() => filter('all')}>{$t('Показать все узлы')}</button>
        </div>
      {/if}
    {/if}
  </section>
{/if}

<style>
  .workspace {
    display: flex;
    flex-wrap: wrap;
    gap: 12px;
    padding: 14px 16px;
    margin-bottom: 16px;
    align-items: end;
  }
  label {
    flex: 1 1 270px;
    min-width: 0;
    font-size: 12px;
    color: #adaeba;
  }
  select {
    display: block;
    min-width: 0;
    font-size: 13px;
    color: #eee;
    text-overflow: ellipsis;
  }
  .scope-summary {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    justify-content: space-between;
    gap: 10px;
    flex-basis: 100%;
    font-size: 12px;
    color: #adaeba;
  }
  b {
    color: #eee;
    font-family: var(--mono);
  }
  button {
    font-size: 12px;
    padding: 7px 10px;
  }
</style>
