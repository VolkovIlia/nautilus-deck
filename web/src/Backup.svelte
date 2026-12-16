<script lang="ts">
  import { onMount } from 'svelte'
  import { t, message, format } from './i18n'
  export let api: (endpoint: string, body?: any) => Promise<any>
  let job = { phase: 'loading', count: 0, size: 0 },
    password = '',
    phrase = '',
    repeat = '',
    code = '',
    error = '',
    editing = false,
    closed = false,
    busy = false
  let timer: ReturnType<typeof setTimeout>
  function clear() {
    password = phrase = repeat = code = ''
  }
  async function refresh(body?: any) {
    clearTimeout(timer)
    busy = true
    error = ''
    try {
      const reply = await api('backup', body)
      if (!reply || closed) return
      job = reply
      editing = false
      if (['working', 'ready'].includes(job.phase))
        timer = setTimeout(refresh, job.phase === 'working' ? 1500 : 5000)
    } catch (e) {
      error = String(e)
    } finally {
      busy = false
      clear()
    }
  }
  onMount(() => {
    void refresh()
    return () => {
      closed = true
      clearTimeout(timer)
      clear()
    }
  })
  function submit() {
    if (phrase !== repeat) {
      error = 'Пароли не совпадают'
      return
    }
    if (!busy) void refresh({ password, phrase, code })
  }
</script>

<section class="panel backup">
  <h2>{$t('Резервная копия')}</h2>
  <p>
    {$t(
      'Остановите узлы и задания. Архив включает данные панели и подключённые базы PostgreSQL. Храните главный ключ отдельно.',
    )}
  </p>
  {#if error}<p role="alert">{$message(error)}</p>{/if}
  {#if job.phase === 'failed'}<p role="alert">
      {$t('Не удалось создать архив. Проверьте место на диске, профили и pg_dump.')}
    </p>{/if}
  {#if job.phase === 'ready'}
    <p>PostgreSQL × {job.count} · {$format.num(job.size / 1048576)} MiB</p>
    <a href="/api/v1/backup/download" download>{$t('Скачать один раз в течение 5 минут')}</a>
  {:else if job.phase === 'working'}<p role="status">{$t('Создаётся резервная копия')}</p>
  {:else if editing}
    <form on:submit|preventDefault={submit}>
      <label>
        {$t('Текущий пароль')}<input
          type="password"
          autocomplete="current-password"
          maxlength="256"
          bind:value={password}
          required
        />
      </label>
      <label>
        {$t('Пароль архива от 16 символов')}<input
          type="password"
          minlength="16"
          maxlength="256"
          autocomplete="new-password"
          bind:value={phrase}
          required
        />
      </label>
      <label>
        {$t('Повторите пароль архива')}<input
          type="password"
          autocomplete="new-password"
          maxlength="256"
          bind:value={repeat}
          required
        />
      </label>
      <label>
        TOTP<input
          autocomplete="one-time-code"
          inputmode="numeric"
          pattern={'[0-9]{6}'}
          maxlength="6"
          bind:value={code}
          required
        />
      </label>
      <button class="primary" disabled={busy}>{$t('Создать архив')}</button>
      <button
        type="button"
        disabled={busy}
        on:click={() => {
          clear()
          editing = false
          error = ''
        }}
      >
        {$t('Отмена')}
      </button>
    </form>
  {:else if job.phase !== 'loading'}
    <button disabled={busy} on:click={() => (editing = true)}>{$t('Подготовить копию')}</button>
  {/if}
  {#if error && !editing}<button disabled={busy} on:click={() => refresh()}>
      {$t('Обновить')}
    </button>{/if}
</section>

<style>
  .backup {
    margin-top: 16px;
    padding: 20px;
    overflow-wrap: anywhere;
  }
  form {
    display: grid;
    max-width: 400px;
    gap: 14px;
  }
  label {
    display: grid;
    gap: 6px;
  }
  a {
    color: inherit;
    text-decoration: underline;
    display: inline-block;
    padding: 10px 0;
  }
  [role='alert'] {
    color: #ff8282;
  }
</style>
