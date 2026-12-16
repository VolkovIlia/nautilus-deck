<script lang="ts">
  import { ChevronDown } from '@lucide/svelte'
  import { format, t } from './i18n'
  export let data: any
  export let unit: string
  let reasons: Record<string, string>
  let rules: Record<string, string>
  $: reasons = {
    entry: $t('Сигнал входа'),
    exit: $t('Сигнал выхода'),
    manual: $t('Ручное поручение'),
    quote: $t('Выход по котировке'),
    risk: $t('Выход по ограничению риска'),
    schedule: $t('Выход по расписанию'),
  }
  $: rules = {
    above: 'EMA(' + data.fast + ') > EMA(' + data.slow + ')',
    below: 'EMA(' + data.fast + ') < EMA(' + data.slow + ')',
    oversold: 'RSI < 30',
    recovered: 'RSI ≥ 55',
    breakout: $t('Цена выше канала'),
    crossdown: $t('Цена ниже EMA'),
    passive: $t('Купить и удерживать'),
    reversion: $t('RSI < 30 и цена ниже EMA'),
  }
  $: entry = data.kind === 'entry'
  $: rule =
    data.rule ||
    (data.signal === 'trend'
      ? entry
        ? 'above'
        : 'below'
      : data.signal === 'reversion'
        ? entry
          ? 'reversion'
          : 'recovered'
        : data.signal === 'breakout' && !entry
          ? 'crossdown'
          : data.signal)
  $: ts = data.ns ? Number(data.ns) / 1e9 : 0
  $: value = (raw: string) => $format.decimal(raw)
  let details: HTMLDetailsElement
  export function reveal() {
    details.open = true
    details.scrollIntoView({ block: 'nearest', behavior: 'smooth' })
  }
  $: reduced = Number(data.requested) > Number(data.quantity)
</script>

<details class="decision" bind:this={details}>
  <summary>
    <div>
      <strong>{reasons[data.kind]}</strong>
      {#if data.plugin}<span>Python · {data.plugin}</span>
      {:else if rule && rules[rule]}<span>{rules[rule]}</span>{/if}
    </div>
    <ChevronDown size={14} />
  </summary>
  {#if ts}
    <div class="line">
      <span>{data.close ? $t('Свеча') : $t('Котировка')}</span>
      <b>{$format.date(ts)} {$format.clock(ts)} {$t('МСК')}</b>
    </div>
  {/if}
  {#if data.close}
    <div class="line"><span>{$t('Закрытие свечи')}</span><b>{value(data.close)} {unit}</b></div>
    <div class="line"><span>EMA({data.fast})</span><b>{value(data.ema_fast)}</b></div>
    <div class="line"><span>EMA({data.slow})</span><b>{value(data.ema_slow)}</b></div>
    <div class="line"><span>RSI({data.fast})</span><b>{value(data.rsi)}</b></div>
    <div class="line"><span>{$t('Верх канала до свечи')}</span><b>{value(data.upper)}</b></div>
    <div class="line">
      <span>{$t('Сигнал входа')} / {$t('Сигнал выхода')}</span>
      <b>{data.enter ? $t('Да') : $t('Нет')} / {data.exit ? $t('Да') : $t('Нет')}</b>
    </div>
  {/if}
  {#if data.kind !== 'manual'}
    <div class="line"><span>{$t('Ориентир цены')}</span><b>{value(data.reference)} {unit}</b></div>
    <div class="line"><span>{$t('Отступ цены, тиков')}</span><b>{data.ticks}</b></div>
  {/if}
  {#if reduced}
    <div class="line">
      <span>{$t('До лимита и округления по лоту')}</span><b>{value(data.requested)} {$t('шт.')}</b>
    </div>
  {/if}
  <div class="line original">
    <span>{$t('При выставлении')}</span>
    <b>
      {value(data.quantity)}
      {#if data.limit}× {value(data.limit)} {unit}{:else}{$t('шт.')}{/if}
    </b>
  </div>
</details>

<style>
  details {
    background: #121b1c;
    border: 1px solid #244141;
    border-radius: 8px;
    padding: 0 12px;
    font-size: 12px;
    margin: 12px 0;
  }
  summary,
  .line {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 8px;
  }
  summary {
    cursor: pointer;
    min-height: 40px;
    padding: 9px 0;
    color: var(--teal);
  }
  summary::-webkit-details-marker {
    display: none;
  }
  summary div {
    display: flex;
    flex-wrap: wrap;
    gap: 4px 10px;
    overflow-wrap: anywhere;
    align-items: center;
  }
  summary span {
    color: #d2dedb;
  }
  summary :global(svg) {
    flex: none;
  }
  details[open] summary :global(svg) {
    transform: rotate(180deg);
  }
  .line {
    padding: 7px 0;
    color: #a6b8b7;
    border-top: 1px solid #ffffff0f;
  }
  b {
    color: #ebeeee;
    text-align: right;
    font: 12px var(--mono);
    overflow-wrap: anywhere;
  }
  strong {
    font-weight: 550;
  }
  .original b {
    color: var(--teal);
  }
</style>
