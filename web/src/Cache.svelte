<script lang="ts">
  import { onMount, onDestroy } from 'svelte'
  import { Database } from '@lucide/svelte'
  import { message, t, format } from './i18n'
  export let api: any
  export let conn: any
  export let account: string
  export let online: boolean
  export let occupied: boolean
  $: mode = conn.env === 'sandbox' ? 'Sandbox' : 'Live'
  let profile: any,
    editing = false,
    busy = false,
    error = '',
    password = '',
    code = '',
    confirm = '',
    username = '',
    database = '',
    port = 5432,
    initialize = false
  function close() {
    password = code = confirm = error = ''
    initialize = editing = false
  }
  onDestroy(close)
  async function read() {
    error = ''
    try {
      profile = await api('cache?' + new URLSearchParams({ connection: conn.id, account }))
    } catch (e) {
      error = String(e)
    }
  }
  onMount(() => {
    read()
  })
  async function save() {
    if (busy || occupied || !online || confirm !== account) return
    busy = true
    error = ''
    try {
      const reply = await api('command', {
        op: 'cache',
        id: crypto.randomUUID(),
        mode,
        connection: conn.id,
        revision: conn.revision,
        account,
        confirm,
        code,
        cache: { username, database, port, password, initialize },
      })
      if (reply) {
        close()
        await read()
      }
    } catch (e) {
      error = String(e)
    } finally {
      code = password = ''
      busy = false
    }
  }
</script>

<section class="panel cache">
  <div class="row wrap">
    <Database size={19} class="teal" />
    <h2>{$t('Кэш торгового узла')}</h2>
    <span class="tag" class:red={mode === 'Live'}>{mode}</span><b>{account}</b>
  </div>
  {#if profile?.kind === 'file'}
    <p>{$t('Профиль управляется файлом postgres.json')}</p>
  {:else if profile}
    {#if profile.kind === 'managed'}
      <p class="teal">
        PostgreSQL {Math.floor(profile.version / 10000)} · {$t('Проверено')}
        {$format.date(profile.checked)}
        {$format.clock(profile.checked)}
        {$t('МСК')}
      </p>
    {:else}
      <p>
        {$t(
          'Для запуска нужна отдельная локальная база PostgreSQL и её владелец. Подготовьте их на сервере.',
        )}
      </p>
    {/if}
    {#if occupied}<p class="warning">{$t('Остановите узел')}</p>{/if}
    {#if editing}
      <form on:submit|preventDefault={save}>
        <p>127.0.0.1 · {$t('Параметры хранятся в зашифрованном виде. Торговля не запускается.')}</p>
        {#if profile.kind === 'managed'}<p>
            {$t('Можно заменить только пароль закреплённой базы')}
          </p>{/if}
        <div class="fields">
          <label>
            {$t('Имя базы')}<input
              required
              maxlength="63"
              pattern="[a-z_][a-z0-9_]*"
              bind:value={database}
            />
          </label>
          <label>
            {$t('Пользователь базы')}<input
              required
              maxlength="63"
              pattern="[a-z_][a-z0-9_]*"
              autocomplete="off"
              bind:value={username}
            />
          </label>
          <label>
            {$t('Порт')}<input type="number" min="1024" max="65535" required bind:value={port} />
          </label>
          <label>
            {$t('Пароль базы')}<input
              type="password"
              maxlength="512"
              autocomplete="new-password"
              required
              bind:value={password}
            />
          </label>
        </div>
        {#if profile.kind === 'missing'}
          <label class="row">
            <input type="checkbox" bind:checked={initialize} />{$t(
              'Создать таблицы Nautilus в пустой базе и закрепить её за этим счётом',
            )}
          </label>
          {#if !initialize}<p>
              {$t('Без создания таблиц можно подключить только ранее привязанную базу Deck.')}
            </p>{/if}
        {/if}
        <div class="fields">
          <label>{$t('Номер счёта')}<input autocomplete="off" required bind:value={confirm} /></label>
          <label>
            {$t('Новый код TOTP')}<input
              inputmode="numeric"
              pattern={'[0-9]{6}'}
              required
              autocomplete="one-time-code"
              bind:value={code}
            />
          </label>
        </div>
        <div class="row wrap">
          <button class="primary" disabled={!online || busy || occupied || confirm !== account}>
            {busy
              ? $t('Подождите…')
              : initialize
                ? $t('Создать схему и сохранить')
                : $t('Проверить и сохранить')}
          </button>
          <button type="button" disabled={busy} on:click={close}>{$t('Отменить')}</button>
        </div>
      </form>
    {:else}
      <button disabled={occupied || !online} on:click={() => (editing = true)}>
        {profile.kind === 'managed' ? $t('Обновить пароль базы') : $t('Настроить PostgreSQL')}
      </button>
    {/if}
  {:else if error}<button on:click={read}>{$t('Повторить')}</button>{/if}
  {#if error}<p class="red">{$message(error)}</p>{/if}
</section>

<style>
  .cache {
    overflow-wrap: anywhere;
  }
  .cache form {
    max-width: 680px;
  }
  .cache .row input[type='checkbox'] {
    flex: none;
    width: 18px;
    margin: 0;
  }
  .cache p {
    margin: 14px 0;
  }
</style>
