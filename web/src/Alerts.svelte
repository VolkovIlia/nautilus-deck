<script lang="ts">
  import { onDestroy } from 'svelte'
  import { t, format, message } from './i18n'
  type Probe = {
    reference: string
    phase: 'waiting' | 'sending' | 'accepted' | 'failed' | 'unknown'
    at: number
    cooldown: number
  }
  export let info: {
    online: boolean
    sent: number | null
    pending: boolean
    codes: string[]
    can_test: boolean
    test: Probe | null
  } | null
  export let api: any
  export let sync: () => Promise<void>
  let confirming = false
  let sending = false
  let error = ''
  let reference = ''
  let timeout: ReturnType<typeof setTimeout>
  onDestroy(() => clearTimeout(timeout))
  $: test = info?.test
  $: allowed = online && info?.online && info.can_test && !test?.cooldown
  $: if (!allowed) confirming = false
  $: if (test && reference === test.reference) reference = ''
  const states = {
    waiting: 'Тест в очереди',
    sending: 'Отправляем тест',
    accepted: 'Приёмник принял тест',
    failed: 'Приёмник не подтвердил тест',
    unknown: 'Результат неизвестен',
  }
  async function checkDelivery() {
    if (!confirming || sending || !allowed) return
    confirming = false
    sending = true
    error = ''
    try {
      const result = await api('command', { id: crypto.randomUUID(), op: 'alert_test', checked: true })
      if (!result?.reference) throw new TypeError()
      reference = result.reference
      clearTimeout(timeout)
      timeout = setTimeout(() => {
        if (reference) {
          reference = ''
          error = 'Ответ не получен. Проверьте результат перед повторной отправкой.'
        }
      }, 30000)
    } catch (e) {
      error =
        e instanceof TypeError || e instanceof DOMException
          ? 'Ответ не получен. Проверьте результат перед повторной отправкой.'
          : String(e)
    } finally {
      await sync()
      sending = false
    }
  }
  export let online: boolean
  const labels: Record<string, string> = {
    api: 'Нет сигнала от панели',
    disk: 'Проверьте свободное место',
    failed: 'Сбой узла за последние 30 минут',
    stale: 'Узел не обновляется',
    quotes: 'Нет актуальных котировок',
    review: 'Требуется сверка',
    expired: 'Истёк дневной допуск',
    journal: 'Ошибка записи журнала',
  }
</script>

<section class="panel alerts">
  <div class="row wrap">
    <h2>{$t('Оповещения вне панели')}</h2>
    {#if !info}<span>{$t('Отключены')}</span>
    {:else if !online}<span>{$t('Связь с сервером потеряна. Данные могут устареть.')}</span>
    {:else if !info.online}<strong class="red">{$t('Служба оповещений недоступна')}</strong>
    {:else if info.pending}<strong class="red">{$t('Не удалось доставить оповещение')}</strong>
    {:else}<strong class="green">{$t('Служба на связи')}</strong>{/if}
  </div>
  {#if info}
    <p>
      {$t('Последняя сводка принята')} · {info.sent
        ? $format.date(info.sent) + ' ' + $format.clock(info.sent) + ' MSK'
        : '—'}
    </p>
    {#each info.codes as code}
      {@const parts = code.split('.')}
      <div class="issue">{parts.length === 2 ? parts[0] + ' · ' : ''}{$t(labels[parts.at(-1)!])}</div>
    {/each}
    <p>{$t('Ответ 2xx подтверждает приём запроса. Доставку на телефон проверьте отдельно.')}</p>
    {#if info.can_test}
      <div class="probe">
        <div role="status">
          {#if reference || sending}
            <strong>{$t('Тест в очереди')} {reference ? '· ' + reference : ''}</strong>
          {:else if test}
            <strong
              class:green={test.phase === 'accepted'}
              class:issue={test.phase === 'failed' || test.phase === 'unknown'}
            >
              {$t(states[test.phase])} · {test.reference}
            </strong>
            <small>{$format.date(test.at)} · {$format.clock(test.at)} MSK</small>
          {/if}
        </div>
        {#if error}<p class="red">{$message(error)}</p>{/if}
        {#if confirming}
          <p>
            {$t(
              'Отправить одно тестовое сообщение на настроенный приёмник? В нём будет только название панели и код проверки.',
            )}
          </p>
          <div class="row wrap">
            <button type="button" class="primary" on:click={checkDelivery}>{$t('Подтвердить')}</button>
            <button type="button" on:click={() => (confirming = false)}>{$t('Отменить')}</button>
          </div>
        {:else}
          <button
            type="button"
            disabled={!allowed || sending || !!reference}
            on:click={() => {
              error = ''
              confirming = true
            }}
          >
            {$t('Отправить тест')}{#if test?.cooldown && online}<span>
                · {test.cooldown}
                {$t('сек.')}
              </span>{/if}
          </button>
        {/if}
      </div>
    {/if}
  {:else}
    <p>{$t('Для оповещений при закрытом браузере настройте службу deck-watch на сервере.')}</p>
  {/if}
</section>

<style>
  .alerts {
    margin: 16px 0;
  }
  .alerts h2 {
    margin: 0;
    margin-right: auto;
  }
  .alerts p {
    margin: 10px 0 0;
    overflow-wrap: anywhere;
  }
  .green {
    color: #00dbc1;
  }
  .probe {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    justify-content: space-between;
    gap: 10px;
    margin-top: 14px;
  }
  .probe small {
    display: block;
    margin-top: 5px;
  }
  .probe p {
    width: 100%;
    margin: 0;
  }
  .probe button {
    min-height: 44px;
  }
  .issue {
    color: #ffd08c;
    margin-top: 10px;
  }
</style>
