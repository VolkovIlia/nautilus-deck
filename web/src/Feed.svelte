<script lang="ts">
  import { format, t } from './i18n'
  import { startupLabels, remainingTime } from './feed'
  export let run: any
  $: feed = run.feed
  $: fresh = feed?.state === 'fresh'
  $: stream = run.stream
  let labels: Record<string, string>
  $: labels = {
    starting: $t('Подключение'),
    scheduled: $t('Ожидание времени старта'),
    idle: $t('Подписка неактивна'),
    waiting: $t('Ожидание первой котировки'),
    fresh: $t('Котировки актуальны'),
    stale: $t('Котировка устарела'),
    future: $t('Время котировки опережает часы узла'),
    unknown: $t('Нет подтверждения котировок'),
  }
</script>

<div class="feed" data-state={feed?.state}>
  {#if stream}
    <span>
      {run.feed_name} · {$t('Лот')}
      {run.lot_size} · {$t('Шаг цены')}
      {$format.decimal(run.price_step)} ₽
    </span>
    {#if stream.retries}<strong class:fresh={stream.connected && fresh}>
        {$t('Переподключения')} · {stream.retries}
      </strong>{/if}
    {#if stream.history === 'error'}<strong>{$t('Не удалось получить часовые свечи')}</strong>
    {:else if stream.history === 'empty'}<strong>{$t('Нет новых закрытых свечей')}</strong>
    {:else if stream.history === 'waiting'}<span>{$t('Ожидание часовых свечей')}</span>{/if}
    {#if stream.last_bar}<span>
        {$t('Последняя свеча')} · {$format.date(stream.last_bar)}
        {$format.clock(stream.last_bar)} MSK
      </span>{/if}
  {/if}
  {#if run.start_at && (run.remaining_ms > 0 || run.startup === 'scheduled')}
    <span class="schedule">
      {$t('Начало')} <b>{$format.date(run.start_at)} {$format.clock(run.start_at).slice(0, 5)}</b>
      {$t('МСК')}
      {#if run.countdownMs > 0}
        · {$t('До старта')} <b>{remainingTime(run.countdownMs, $t('дн.'))}</b>
      {/if}
    </span>
  {/if}
  {#if startupLabels[run.startup]}
    <strong class="startup" class:fresh={['matched', 'reviewed'].includes(run.startup)}>
      {$t(startupLabels[run.startup])}
    </strong>
    {#if run.startup === 'position'}
      <span>
        {$t('До запуска')} <b>{$format.decimal(run.prior_units)}</b> · {$t('Узел')}
        <b>{$format.decimal(run.units)}</b>
        {$t('шт.')}
      </span>
    {/if}
  {/if}
  <strong class:fresh><i></i>{labels[feed?.state] || labels.unknown}</strong>
  {#if feed?.quote_ms != null}
    <span>{$format.clock(feed.quote_ms / 1000)} {$t('МСК')}</span>
    {#if feed.age_ms >= 0 && feed.state !== 'unknown'}
      <span>{$t('Возраст')} {$format.num(feed.age_ms / 1000, 1)} {$t('сек.')}</span>
    {/if}
  {/if}
  {#if fresh}
    <span>
      {$t('Спрос')} <b>{$format.decimal(run.bid)}</b> / {$t('Предложение')}
      <b>{$format.decimal(run.ask)}</b>
    </span>
  {/if}
  {#if feed?.cash_available === false}<strong>{$t('Нет баланса в кэше узла')}</strong>{/if}
</div>

<style>
  .feed {
    display: flex;
    align-items: center;
    gap: 6px 15px;
    flex-wrap: wrap;
    font-size: 12px;
    color: #b1b2bc;
    line-height: 1.55;
    min-width: 0;
  }
  strong {
    font-weight: 550;
    color: #f6bf66;
  }
  .fresh {
    color: #00d8be;
  }
  i {
    display: inline-block;
    width: 7px;
    height: 7px;
    border-radius: 50%;
    background: currentColor;
    margin-right: 7px;
    vertical-align: 1px;
  }
  b {
    font:
      500 13px 'IBM Plex Mono',
      monospace;
    color: #f3f4f6;
  }
</style>
