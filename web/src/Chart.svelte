<script lang="ts">
  import { t } from './i18n'
  export let lines = '[]'
  export let keepRange = false
  export let rows: any[] = []
  export let candles = false
  export let fills: any[] = []
  export let height = 235
  export let precision = 2
  const chart = import('./PriceSeries.svelte')
</script>

{#await chart}
  <div style:height={height + 'px'} aria-busy="true">{$t('Подождите…')}</div>
{:then module}
  <svelte:component
    this={module.default}
    {rows}
    {candles}
    {fills}
    {lines}
    {keepRange}
    {height}
    {precision}
  />
{:catch}
  <p role="status" class="warning">
    {$t('График не загрузился. Проверьте соединение и обновите страницу.')}
  </p>
{/await}
