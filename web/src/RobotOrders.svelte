<script lang="ts">
  import { ChevronRight } from '@lucide/svelte'
  import { format, t } from './i18n'
  import { statuses } from './orders'
  import { executionLabel, orderHighlight } from './scope'
  export let node: any
  export let online: boolean
  export let inspect: (node: any, id: string) => void
  $: summary = orderHighlight(node)
  $: order = summary.order
  $: stale = !online || node.phase === 'stale'
</script>

{#if order}
  <button type="button" class="robot-orders" on:click={() => inspect(node, order.id)}>
    <span class="context" class:red={node.mode === 'Live'}>
      {executionLabel(node, $t)} · {node.strategy.symbol} · v{node.strategy.version} · {node.id.slice(
        0,
        8,
      )}
    </span>
    <span class="line">
      <strong class:teal={order.side === 'BUY'} class:red={order.side === 'SELL'}>
        {order.side === 'BUY' ? $t('Покупка') : $t('Продажа')} · {order.qty} × {$format.price(
          order.price,
        )} ₽
      </strong>
      <ChevronRight size={16} />
    </span>
    <span class="line">
      <span>
        {order.restored
          ? $t('Из предыдущего запуска')
          : order.origin === 'manual'
            ? $t('Вручную')
            : order.origin === 'robot'
              ? $t('Робот')
              : $t('Источник неизвестен')}
      </span>
      <span>{$t(statuses[order.status] || order.status)}</span>
    </span>
    <progress max={+order.qty} value={+order.filled} aria-label={$t('Исполнено')}></progress>
    <span class="line">
      <span>{$t('Исполнено')} {order.filled} / {order.qty} {$t('шт.')}</span>
      <span class:amber={stale}>
        {stale ? $t('Снимок устарел') : $t('Активные') + ' · ' + summary.active}
      </span>
    </span>
  </button>
{/if}

<style>
  .robot-orders {
    display: grid;
    grid-template-columns: minmax(0, 1fr);
    gap: 7px;
    width: 100%;
    margin: 10px 0 14px;
    padding: 12px;
    background: var(--bg);
    text-align: left;
    font-size: 12px;
    font-weight: 400;
    line-height: 1.4;
    white-space: normal;
    overflow-wrap: anywhere;
  }
  .robot-orders:hover {
    border-color: var(--teal);
  }
  .line {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 6px;
    flex-wrap: wrap;
  }
  .context:not(.red),
  .line:last-child {
    color: var(--muted);
  }
  strong {
    font-size: 14px;
    font-weight: 600;
  }
  progress {
    width: 100%;
    height: 4px;
    margin: 0;
  }
</style>
