<script lang="ts">
  import { onDestroy } from 'svelte'
  import { t, format, message } from './i18n'
  export let api: any
  export let conn: any
  export let account: string
  export let occupied: boolean
  export let online: boolean
  export let sync: () => Promise<void>
  export let balance: () => Promise<void>
  export let select: (id: string, account: string) => void
  let op = '',
    code = '',
    name = '',
    error = '',
    previous = '',
    busy = false,
    confirmed = false,
    checked = false
  let rubles: number | undefined
  let count: number | undefined
  let disposed = false
  $: receipt = conn.sandbox_result
  $: canFund =
    account &&
    conn.accounts.some((a: any) => a.id === account && a.access === 'ACCOUNT_ACCESS_LEVEL_FULL_ACCESS')
  $: changed = op && (receipt?.id || '') !== previous
  $: opening = op === 'sandbox_open'
  $: ready =
    online &&
    !busy &&
    !changed &&
    confirmed &&
    /^\d{6}$/.test(code) &&
    (receipt?.status !== 'unknown' || checked) &&
    (opening
      ? name.trim().length > 0
      : canFund && !occupied && Number.isInteger(rubles) && Number(rubles) > 0 && Number(rubles) <= 1e9)
  function edit(next = '') {
    op = next
    previous = receipt?.id || ''
    confirmed = checked = false
    error = code = name = ''
    count = rubles = undefined
  }
  onDestroy(() => {
    disposed = true
    edit()
  })
  async function send(action: string, params: any = {}) {
    return api('command', {
      op: action,
      id: crypto.randomUUID(),
      mode: 'Sandbox',
      connection: conn.id,
      revision: conn.revision,
      ...params,
    })
  }
  async function refresh() {
    if (busy || !online) return
    busy = true
    error = ''
    count = undefined
    try {
      const data = await send('sandbox_refresh')
      count = data?.count
      await sync()
    } catch (e) {
      error = String(e)
    } finally {
      busy = false
    }
  }
  async function submit() {
    if (!ready || !op) return
    busy = true
    error = ''
    const wasOpen = opening
    try {
      const result = await send(op, {
        previous,
        checked,
        code,
        ...(wasOpen
          ? { name: name.trim(), confirm: name.trim() }
          : { account, confirm: account, rubles }),
      })
      if (!result || disposed) return
      edit()
      if (wasOpen) {
        try {
          await send('sandbox_refresh')
        } catch (e) {
          error = String(e)
        }
      } else await balance()
    } catch (e) {
      error =
        e instanceof TypeError || e instanceof DOMException
          ? 'Связь прервалась. Проверьте счета и баланс перед повтором.'
          : String(e)
    } finally {
      code = ''
      confirmed = false
      if (!disposed) await sync()
      busy = false
    }
  }
</script>

<section class="panel sandbox">
  <h2>{$t('Учебный счёт Т-Банка')}</h2>
  <p>{conn.name} · Sandbox · {$t('Только виртуальные рубли')}</p>
  {#if receipt}
    <div class="receipt" class:uncertain={receipt.status === 'unknown'}>
      <div class="row wrap">
        <strong>{receipt.op === 'sandbox_open' ? $t('Открытие счёта') : $t('Пополнение')}</strong>
        <span>{$format.date(receipt.at)} {$format.clock(receipt.at)} MSK</span>
      </div>
      {#if receipt.name}<div>{receipt.name}</div>{/if}
      {#if receipt.account}<div>{$t('Счёт')} · {receipt.account}</div>{/if}
      {#if receipt.rubles}<div>{$t('Сумма')} · {$format.num(receipt.rubles, 0)} ₽</div>{/if}
      {#if receipt.status === 'confirmed'}
        <b>{$t('Подтверждено Т-Банком')}</b>
        {#if receipt.balance != null}<div>
            {$t('Остаток после операции')} · {$format.price(receipt.balance)} ₽
          </div>{/if}
        {#if !conn.accounts.some((a: any) => a.id === receipt.account)}
          <p>{$t('Счёт пока отсутствует в списке. Обновите счета.')}</p>
        {:else if account !== receipt.account}
          <button
            type="button"
            disabled={busy || !online}
            on:click={() => select(conn.id, receipt.account)}
          >
            {$t('Выбрать этот счёт')}
          </button>
        {/if}
      {:else if busy}<span>{$t('Подождите…')}</span>
      {:else}<p role="alert">
          {$t('Т-Банк не подтвердил операцию. Проверьте счета и баланс перед повтором.')}
        </p>{/if}
    </div>
  {/if}
  {#if !op}
    <div class="row wrap">
      <button type="button" disabled={busy || !online} on:click={refresh}>{$t('Обновить счета')}</button>
      <button type="button" disabled={busy || !online} on:click={() => edit('sandbox_open')}>
        {$t('Открыть счёт Sandbox')}
      </button>
      {#if canFund}<button
          type="button"
          disabled={occupied || busy || !online}
          on:click={() => edit('sandbox_fund')}
        >
          {$t('Пополнить виртуальными рублями')}
        </button>{/if}
    </div>
    {#if count != null}<p>{$t('Открытых счетов')} · {count}</p>{/if}
    {#if occupied}<p>{$t('Перед пополнением остановите узел Sandbox на этом счёте.')}</p>{/if}
  {:else}
    <form on:submit|preventDefault={submit}>
      {#if opening}
        <label>
          {$t('Название счёта')}<input
            maxlength="40"
            required
            disabled={busy}
            bind:value={name}
            on:input={() => (confirmed = false)}
          />
        </label>
      {:else}
        <label>
          {$t('Виртуальные рубли')}<input
            type="number"
            min="1"
            max="1000000000"
            step="1"
            required
            disabled={busy}
            bind:value={rubles}
            on:input={() => (confirmed = false)}
          />
        </label>
      {/if}
      <label class="tick">
        <input type="checkbox" disabled={busy} bind:checked={confirmed} />
        {opening
          ? $t('Открыть счёт Sandbox') + ' · ' + name.trim()
          : $t('Пополнение') + ' · ' + account + ' · ' + (rubles ? $format.num(rubles, 0) : '—') + ' ₽'}
      </label>
      {#if receipt?.status === 'unknown'}<label class="tick">
          <input type="checkbox" disabled={busy} bind:checked />{$t(
            'Проверил результат предыдущей операции у брокера',
          )}
        </label>{/if}
      <label>
        TOTP<input
          autocomplete="one-time-code"
          inputmode="numeric"
          pattern={'[0-9]{6}'}
          maxlength="6"
          required
          disabled={busy}
          bind:value={code}
        />
      </label>
      {#if changed && !busy}<p class="red">
          {$t('Операции Sandbox изменились. Проверьте последнее подтверждение.')}
        </p>{/if}
      <div class="row wrap">
        <button type="submit" class="primary" disabled={!ready}>
          {busy ? $t('Подождите…') : $t('Подтвердить')}
        </button>
        <button type="button" disabled={busy} on:click={() => edit()}>{$t('Назад')}</button>
      </div>
    </form>
  {/if}
  {#if error}<p class="red" role="alert">{$message(error)}</p>{/if}
</section>

<style>
  .sandbox {
    margin: 16px 0;
    overflow-wrap: anywhere;
    min-width: 0;
  }
  .receipt {
    padding: 14px;
    background: #00dbc10a;
    border-left: 3px solid #00dbc1;
    display: grid;
    gap: 6px;
    margin-bottom: 16px;
  }
  .receipt b {
    color: #00dbc1;
  }
  .receipt.uncertain {
    border-color: #ffd08c;
    background: #ffd08c08;
  }
  .receipt span {
    color: #aaaeba;
  }
  .receipt button {
    justify-self: start;
  }
  form {
    display: grid;
    gap: 14px;
    max-width: 530px;
  }
  .tick {
    display: flex;
    align-items: center;
    gap: 9px;
  }
  .tick input {
    flex-shrink: 0;
  }
  button {
    white-space: normal;
    height: auto;
    min-height: 38px;
    max-width: 100%;
  }
</style>
