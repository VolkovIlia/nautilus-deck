<script lang="ts">
  import { t, format, message } from './i18n'
  export let account: string
  export let snapshot: any
  export let busy: boolean
  export let failure: string
  export let stale: boolean
</script>

<div class="account-status" class:warning={stale || !!failure}>
  <span>{$t('Счёт')} · {account}</span>
  {#if snapshot}
    <span>{$format.date(snapshot.observed)} · {$format.clock(snapshot.observed)} {$t('МСК')}</span>
  {/if}
  {#if stale}<strong>{$t('Данные счёта устарели')}</strong>{/if}
  {#if busy}<span>{$t('Обновляем данные счёта…')}</span>
  {:else if failure}<strong>{$t('Не удалось обновить данные счёта')}</strong>
    <span>{$message(failure)}</span>
  {/if}
</div>

<style>
  .account-status {
    display: flex;
    flex-wrap: wrap;
    gap: 4px 12px;
    margin: 8px 0;
    font-size: 12px;
    line-height: 1.55;
    overflow-wrap: anywhere;
  }
  .account-status:not(.warning) {
    color: var(--muted);
  }
  strong {
    width: 100%;
  }
</style>
