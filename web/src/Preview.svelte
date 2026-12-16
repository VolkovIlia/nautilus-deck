<script lang="ts">
  import { t, toggleLanguage, language } from './i18n'
  import Orders from './Orders.svelte'
  import { ArrowLeftRight, FlaskConical } from '@lucide/svelte'
  export let run: any
  let demo = true
</script>

<main>
  <div class="top">
    <h1>Nautilus <span>Deck</span></h1>
    <div class="spacer"></div>
    <button on:click={toggleLanguage}>{$language === 'ru' ? 'English' : 'Русский'}</button><small>
      {$t('Автономный просмотр · Без доступа к счёту')}
    </small>
  </div>
  <div class="buttons">
    <button class:chosen={demo} on:click={() => (demo = true)}>
      <ArrowLeftRight size={16} />
      {$t('Демо · 5 заявок')}
    </button>
    <button class:chosen={!demo} on:click={() => (demo = false)}>
      <FlaskConical size={16} />
      {$t('Бэктест ·')}
      {run.order_log.length}
      {$t('заявок')}
    </button>
  </div>
  <p>
    {demo
      ? $t('Выберите заявку в таблице, чтобы увидеть уровень цены, исполненный объём и решения робота.')
      : $t(
          'EMA Trend · SBER · 3–28 августа 2026 · BacktestNode на синтетических свечах. Время московское.',
        )}
  </p>
  {#key demo}<Orders {demo} historical={!demo} runs={demo ? [] : [run]} />{/key}
</main>

<style>
  main {
    max-width: 1180px;
    padding-top: 22px;
  }
  .top,
  .buttons {
    display: flex;
    align-items: center;
    gap: 12px;
    flex-wrap: wrap;
  }
  .buttons {
    margin-top: 24px;
  }
  h1 span {
    color: var(--teal);
  }
  @media (max-width: 520px) {
    .buttons {
      gap: 4px;
    }
    .buttons button {
      padding: 10px 6px;
      font-size: 12px;
    }
    .top .spacer {
      display: none;
    }
  }
</style>
