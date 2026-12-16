<script lang="ts">
  import { ChevronRight } from '@lucide/svelte'
  import { format, t } from './i18n'
  import type { matchLevels } from './depth'
  export let book: any
  export let view: ReturnType<typeof matchLevels>
  export let account: string
  export let mode: string
  export let stale: boolean
  export let inspect: (node: any, id: string) => void
</script>

<div class="depth">
  <div class="row wrap">
    <h2>{$t('Стакан')}</h2>
    <div class="spacer"></div>
    {#if book.spread != null}<span>{$t('Спред')} · <b>{$format.price(book.spread)}</b></span>{/if}
  </div>
  {#if !book.consistent}
    <p class="warning">{$t('Стакан несогласован. Обновите котировки.')}</p>
  {:else if !view.rows.length}
    <p>{$t('В снимке нет ценовых уровней')}</p>
  {:else}
    <div class="ladder" class:stale>
      <strong class="teal">{$t('Покупка')}</strong><strong class="red">{$t('Продажа')}</strong>
      {#each view.rows as row}
        {#each row as cell}
          <div class="level" class:ask={cell.side === 'asks'} class:matched={cell.highlight}>
            {#if cell.level}
              <div class="volume" style:width={cell.width + '%'}></div>
              <b>{cell.highlight ? '◆ ' : ''}{$format.price(cell.level.decimal)}</b>
              <span>{cell.level.quantity}</span>
            {:else}—{/if}
          </div>
        {/each}
      {/each}
    </div>
    <small>{$t('Цена и объём источника. Полосы показывают объём уровня.')}</small>
  {/if}
  {#if mode && account}
    <div class="row wrap titleline">
      <strong>{$t('Заявки узлов')} · {view.orders.length}</strong>
      <span class:red={mode === 'Live'}>{mode} · {account}</span>
    </div>
    {#each view.orders as item}
      {@const buy = item.side === 'bids'}
      <button class="depth-order" on:click={() => inspect(item.node, item.order.id)}>
        <span>
          <strong class:teal={buy} class:red={!buy}>
            {item.level >= 0 ? '◆ ' : ''}{buy ? $t('Покупка') : $t('Продажа')} · {$format.price(
              item.order.price,
            )}
          </strong>
          <small>
            {item.node.strategy.name} · {item.node.id.slice(0, 8)} · {item.order.origin === 'robot'
              ? $t('Робот')
              : item.order.origin === 'manual'
                ? $t('Вручную')
                : $t('Источник неизвестен')}
          </small>
          <small>
            {$t('Исполнено')}
            {item.order.filled} / {item.order.qty}
            {$t('шт.')}
            {#if item.level < 0}
              · {$t('Нет совпадения в стакане')}{/if}
          </small>
          {#if item.node.phase === 'stale'}<small class="amber">{$t('Снимок устарел')}</small>{/if}
        </span>
        <ChevronRight size={18} />
      </button>
    {/each}
    {#if view.orders.length}<small>
        {$t('◆ Совпали цена и сторона. Стакан не подтверждает размещение заявки.')}
      </small>{/if}
  {/if}
</div>

<style>
  .depth {
    min-width: 0;
    overflow-wrap: anywhere;
  }
  .ladder {
    display: grid;
    grid-template-columns: repeat(2, minmax(0, 1fr));
    gap: 3px 6px;
    margin: 14px 0 8px;
  }
  .ladder.stale {
    opacity: 0.68;
  }
  .ladder strong {
    text-align: center;
    font-size: 12px;
    margin-bottom: 6px;
  }
  .level {
    position: relative;
    display: flex;
    flex-direction: row-reverse;
    align-items: center;
    justify-content: space-between;
    gap: 4px;
    padding: 6px;
    font: 12px var(--mono);
    color: var(--teal);
    background: var(--bg);
    border-radius: 4px;
  }
  .level.ask {
    flex-direction: row;
    color: #ff8294;
  }
  .level .volume {
    position: absolute;
    inset: 0 0 0 auto;
    background: currentColor;
    opacity: 0.17;
    border-radius: 4px;
  }
  .ask .volume {
    inset: 0 auto 0 0;
  }
  .level.matched {
    box-shadow: inset 0 0 0 1px currentColor;
  }
  .level span {
    color: #ddd;
    position: relative;
  }
  b {
    font-family: var(--mono);
  }
  small {
    display: block;
    font-size: 12px;
    line-height: 1.55;
    margin: 4px 0;
    color: var(--muted);
  }
  .titleline {
    margin: 18px 0 10px;
    justify-content: space-between;
  }
  .depth-order {
    width: 100%;
    margin-bottom: 8px;
    white-space: normal;
    text-align: left;
    justify-content: space-between;
    background: var(--bg);
    padding: 12px;
  }
  .depth-order span {
    min-width: 0;
  }
</style>
