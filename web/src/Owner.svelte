<script lang="ts">
  import { onDestroy } from 'svelte'
  import { t, message } from './i18n'
  export let api: (endpoint: string, body: any) => Promise<any>
  export let lock: () => void
  export let remaining: number

  let editing = false,
    busy = false,
    saved = false
  let password = '',
    replacement = '',
    repeat = '',
    code = '',
    newCode = '',
    error = ''
  let pair: any,
    generation = 0
  let expiry: ReturnType<typeof setTimeout>

  function reset() {
    generation++
    clearTimeout(expiry)
    password = replacement = repeat = code = newCode = error = ''
    pair = null
    saved = editing = busy = false
  }
  onDestroy(reset)
  async function submit() {
    if (busy) return
    if (!pair && replacement !== repeat) {
      error = $t('Пароли не совпадают')
      return
    }
    const version = generation
    busy = true
    error = ''
    try {
      if (!pair) {
        const reply = await api('owner/prepare', { password, replacement })
        if (!reply || version !== generation) return
        pair = reply
        expiry = setTimeout(() => {
          reset()
          error = $t('Срок настройки истёк. Начните заново.')
        }, reply.seconds * 1000)
      } else if (saved) {
        const result = await api('owner/confirm', { id: pair.id, code, new_code: newCode })
        if (result) lock()
      }
    } catch (e) {
      if (version === generation) error = String(e)
    } finally {
      if (version === generation) {
        password = replacement = repeat = code = newCode = ''
        busy = false
      }
    }
  }
</script>

<section class="panel owner">
  <h2>{$t('Доступ владельца')}</h2>
  <p>{$t('Осталось резервных кодов')} · {remaining}</p>
  {#if !editing}
    <button on:click={() => (editing = true)}>{$t('Обновить пароль и 2FA')}</button>
  {:else}
    <form on:submit|preventDefault={submit}>
      {#if !pair}
        <p>
          {$t(
            'Будут заменены ключ TOTP и все резервные коды. Чтобы оставить текущий пароль, не заполняйте два последних поля.',
          )}
        </p>
        <label>
          {$t('Текущий пароль')}<input
            type="password"
            required
            autocomplete="current-password"
            maxlength="256"
            bind:value={password}
          />
        </label>
        <div class="fields">
          <label>
            {$t('Новый пароль')}<input
              type="password"
              autocomplete="new-password"
              minlength="14"
              maxlength="256"
              bind:value={replacement}
            />
          </label>
          <label>
            {$t('Повторите пароль')}<input
              type="password"
              autocomplete="new-password"
              maxlength="256"
              bind:value={repeat}
            />
          </label>
        </div>
      {:else}
        <p>
          {$t(
            'Добавьте ключ в приложение TOTP и сохраните новые резервные коды офлайн. На подтверждение есть пять минут.',
          )}
        </p>
        <div class="pairing">
          <div><img src={pair.qr} alt="TOTP QR" width="216" height="216" /><code>{pair.seed}</code></div>
          <div class="codes">
            {#each pair.codes as secret}<code>{secret}</code>{/each}
          </div>
        </div>
        <label class="row">
          <input type="checkbox" required bind:checked={saved} />{$t('Новые коды сохранены')}
        </label>
        <div class="fields">
          <label>
            {$t('Прежний TOTP или резервный код')}<input
              autocomplete="off"
              type="password"
              required
              bind:value={code}
            />
          </label>
          <label>
            {$t('Код нового приложения')}<input
              autocomplete="off"
              required
              inputmode="numeric"
              pattern={'[0-9]{6}'}
              bind:value={newCode}
            />
          </label>
        </div>
        <p>
          {$t(
            'После подтверждения войдите заново со следующим кодом нового приложения. Торговые узлы продолжат работу.',
          )}
        </p>
      {/if}
      <div class="row">
        <button class="primary" disabled={busy}>{pair ? $t('Подтвердить') : $t('Далее')}</button>
        <button type="button" disabled={busy} on:click={reset}>{$t('Отменить')}</button>
      </div>
    </form>
  {/if}
  {#if error}<p class="red" role="alert">{$message(error)}</p>{/if}
</section>

<style>
  .owner {
    margin-top: 16px;
  }
  form {
    display: grid;
    gap: 14px;
    max-width: 680px;
    grid-template-columns: minmax(0, 1fr);
  }
  .pairing {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 24px;
  }
  .pairing div {
    min-width: 0;
  }
  img {
    background: white;
    max-width: 100%;
    height: auto;
    aspect-ratio: 1;
  }
  code {
    font: 13px var(--mono);
    display: block;
    overflow-wrap: anywhere;
    user-select: all;
    line-height: 1.9;
  }
</style>
