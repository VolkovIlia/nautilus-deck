<script lang="ts">
  import { t, format } from './i18n'
  import { reason } from './evaluation'
  export let run: any
  $: item = run?.evaluation
</script>

{#if item}
  <div class="evaluation">
    <small>{$t('Последнее решение')} · {$format.date(item.time)} {$format.clock(item.time)} MSK</small>
    <strong class:teal={item.reason === 'submitted'}>{reason(item, $t)}</strong>
  </div>
{:else if run?.warmup}
  <span>
    {run.warmup.ready
      ? $t('Ожидание решения')
      : $t('Прогрев') + ' ' + run.warmup.count + ' / ' + run.warmup.target}
  </span>
{/if}

<style>
  .evaluation {
    display: grid;
    gap: 4px;
    padding: 8px 0;
    font-size: 13px;
    overflow-wrap: anywhere;
  }
  small {
    color: #93a6b0;
  }
</style>
