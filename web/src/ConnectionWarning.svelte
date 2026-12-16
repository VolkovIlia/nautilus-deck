<script lang="ts">
  import { RefreshCw } from '@lucide/svelte'
  import { t } from './i18n'
  export let fresh: boolean
  export let elapsed: number
  export let busy: boolean
  export let refresh: () => void
</script>

<div class="warning connection-warning">
  <div>
    <strong>
      {fresh
        ? $t('WebSocket недоступен. Получаем снимки по HTTP.')
        : $t('Данные устарели. Проверяем связь с сервером.')}
    </strong>
    <span>{$t('Возраст снимка')} · {Math.floor(elapsed / 1000)} {$t('сек.')}</span>
    {#if fresh}<span>{$t('Для узлов доступны пауза, отмена заявок и остановка.')}</span>{/if}
  </div>
  <button type="button" disabled={busy} on:click={refresh} aria-label={$t('Обновить снимок')}>
    <RefreshCw size={17} />
  </button>
</div>

<style>
  .connection-warning {
    display: flex;
    align-items: center;
    gap: 12px;
    justify-content: space-between;
    font-size: 13px;
    line-height: 1.55;
    margin: 12px 0;
  }
  span,
  strong {
    display: block;
  }
  button {
    min-width: 42px;
    min-height: 42px;
    justify-content: center;
    padding: 8px;
  }
</style>
