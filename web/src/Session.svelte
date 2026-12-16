<script lang="ts">
  import { onMount } from 'svelte'
  import { t, message, language, toggleLanguage } from './i18n'
  import App from './App.svelte'

  const storageKey = 'deck.logoutPending'
  function logoutPending() {
    try {
      return localStorage.getItem(storageKey) !== null
    } catch {
      return false
    }
  }
  let outdated = false
  let pending = logoutPending()
  let locked = pending
  let busy = false,
    password = '',
    code = '',
    error = ''

  // Destroy the complete workspace, including drafts and outstanding requests.
  function lock() {
    outdated = false
    locked = true
    password = code = error = ''
  }

  function signOut() {
    lock()
    pending = true
    try {
      localStorage.setItem(storageKey, '1')
    } catch {
      /* Always attempt server revocation, even at storage quota. */
    }
    revoke()
  }

  async function revoke() {
    if (!pending || busy) return
    busy = true
    try {
      const res = await fetch('/api/v1/logout', {
        method: 'POST',
        body: '{}',
        headers: { 'Content-Type': 'application/json' },
        signal: AbortSignal.timeout(8000),
      })
      if (res.ok || res.status === 401) {
        try {
          localStorage.removeItem(storageKey)
        } catch {
          /* Server already confirmed. */
        }
        pending = false
      }
    } catch {
      /* Leave the pending warning visible until the owner retries. */
    } finally {
      busy = false
    }
  }

  function storage(event: StorageEvent) {
    if (event.key !== storageKey) return
    lock()
    pending = event.newValue !== null
  }

  onMount(() => {
    if (pending) revoke()
  })

  async function signIn() {
    if (busy || pending) return
    busy = true
    error = ''
    try {
      const response = await fetch('/api/v1/login', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ password, code }),
        signal: AbortSignal.timeout(20000),
      })
      if (!response.ok) {
        const body = await response.json().catch(() => ({}))
        error = body.detail || $t('Нет ответа •') + ' ' + response.status
      } else if (!pending) locked = false
    } catch {
      error = $t('Связь с сервером потеряна. Данные могут устареть.')
    } finally {
      password = code = ''
      busy = false
    }
  }
</script>

<svelte:window
  on:online={revoke}
  on:storage={storage}
  on:pageshow={(e) => {
    if (e.persisted) location.reload()
  }}
/>
{#if outdated}
  <main class="auth">
    <section class="panel" role="alert">
      <h2>{$t('Обновите страницу')}</h2>
      <p>{$t('Версии панели и сервера несовместимы. Вкладка больше не отправляет команды.')}</p>
      <p>
        {$t(
          'Роботы могут продолжать работу. Проверьте журнал команд и заявки перед повторной отправкой.',
        )}
      </p>
      <button class="primary" on:click={() => location.reload()}>{$t('Обновить страницу')}</button>
      <button on:click={signOut}>{$t('Выйти')}</button>
    </section>
  </main>
{:else if locked}
  <main class="auth">
    <form class="panel" on:submit|preventDefault={signIn}>
      <img src="/mark.svg" width="50" alt="" />
      <h1>Nautilus Deck</h1>
      <button type="button" on:click={toggleLanguage}>
        {$language === 'ru' ? 'English' : 'Русский'}
      </button>
      <p>{$t('Вход владельца')}</p>
      {#if pending}
        <p class="warning" role="alert">{$t('Экран заблокирован. Сервер ещё не подтвердил выход.')}</p>
        <button type="button" class="primary" disabled={busy} on:click={revoke}>
          {$t('Повторить выход')}
        </button>
      {:else}
        <label>
          {$t('Пароль')}<input
            required
            type="password"
            autocomplete="current-password"
            bind:value={password}
          />
        </label>
        <label>
          {$t('Код TOTP или восстановления')}<input
            required
            autocomplete="one-time-code"
            bind:value={code}
          />
        </label>
        <button class="primary" disabled={busy}>{$t('Войти')}</button>{#if error}<p class="red">
            {$message(error)}
          </p>{/if}
      {/if}
    </form>
  </main>
{:else}<App {lock} {signOut} incompatible={() => (outdated = true)} />{/if}
