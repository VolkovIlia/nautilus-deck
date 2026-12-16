<script lang="ts">
  import { format, t, message } from './i18n'
  import Limits from './Limits.svelte'
  export let phases: Record<string, string>
  export let api: any
  export let download: any
  export let labels: Record<string, string>
  export let run = ''
  export let strategies: any[] = []
  let selection = strategies[0]?.id || ''
  let result: any = null,
    busy = false,
    error = ''
  const groups: Record<string, string> = {
    headless: 'Без WebSocket',
    connected: 'С WebSocket',
    headless_research: 'Без WebSocket · исследование',
    connected_research: 'С WebSocket · исследование',
  }
  const metrics: Record<string, string> = {
    api_rss: 'RSS API · MiB',
    node_rss: 'RSS узла · MiB',
    combined_rss: 'RSS вместе · MiB',
    api_cpu: 'CPU API · %',
    node_cpu: 'CPU узла · %',
    age_ms: 'Возраст котировки · мс',
    temperature: 'Температура · °C',
  }
  $: stats = result?.stats
  $: current = strategies.find((s) => s.id === selection)
  async function load() {
    if (busy) return
    busy = true
    result = null
    error = ''
    try {
      result = await api('observation?' + new URLSearchParams(run ? { run } : { strategy: selection }))
    } catch (e) {
      error = String(e)
    } finally {
      busy = false
    }
  }
</script>

<section class="observation panel">
  <div class="row wrap">
    <h2>{run ? $t('Наблюдение за узлом') : $t('Последний автозапуск Sandbox')}</h2>
    {#if !run}
      <select
        aria-label={$t('Стратегия для проверки Sandbox')}
        disabled={busy}
        bind:value={selection}
        on:change={() => (result = null)}
      >
        {#each strategies as s}<option value={s.id}>{s.name} · {s.symbol} · v{s.version}</option>{/each}
      </select>
    {/if}
    <button type="button" disabled={busy || (!run && !current)} on:click={load}>
      {busy ? $t('Подождите…') : result ? $t('Обновить') : $t('Показать замеры')}
    </button>
    {#if result?.run}<button
        type="button"
        on:click={() => download(result, 'observation-' + result.run)}
      >
        JSON
      </button>{/if}
  </div>
  {#if error}<p class="red">{$message(error)}</p>
  {:else if result && !result.run}<p>{$t('Для этой стратегии нет автоматических запусков Sandbox.')}</p>
  {:else if result}
    <p>
      {result.mode} · {phases[result.phase]} · {result.account || $t('Локальное исполнение')} · {result
        .strategy.name} · v{result.strategy.version} · {result.strategy.symbol} · {result.run.slice(
        0,
        8,
      )}
    </p>
    <p>
      {$t('Сравнение на момент запроса')} · {$format.date(result.generated)}
      {$format.clock(result.generated)} MSK
    </p>
    <div class="checks">
      {#each [['same_strategy', 'Стратегия и модуль'], ['same_engine', 'Сборка форка'], ['same_risk', 'Сохранённые лимиты']] as pair}
        <div>
          <small>{$t(pair[1])}</small><b class:bad={!result[pair[0]]}>
            {result[pair[0]] ? $t('Совпадают') : $t('Совпадение не подтверждено')}
          </b>
        </div>
      {/each}
    </div>
    {#if result.risk && !result.same_risk}<details>
        <summary>{$t('Сравнить лимиты')}</summary>
        <Limits
          {labels}
          values={result.risk}
          next={result.current_risk}
          heading={$t('При запуске')}
          target={$t('Сохранено')}
        />
      </details>{/if}
    {#if result.mode === 'Sandbox'}<p class="bad">
        {$t(
          'Sandbox не проверяет все ограничения Live. Сверьте исполнение, комиссию и позиции с брокером.',
        )}
      </p>{/if}
    {#if stats}
      <p>
        {stats.arch} · {$format.date(stats.first)}
        {$format.clock(stats.first)} — {$format.date(stats.last)}
        {$format.clock(stats.last)} MSK
      </p>
      {#if ['starting', 'running', 'paused', 'stale'].includes(result.phase) && result.generated - stats.last > result.max_gap}<p
          class="bad"
        >
          {$t('Замеры перестали поступать')}
        </p>{/if}
      <div class="checks">
        <div>
          <small>{$t('Самая длинная серия без замечаний')}</small><b>
            {$format.num(stats.longest / 3600, 2)}
            {$t('ч')}
          </b>
        </div>
        <div>
          <small>{$t('Пропуски наблюдения')}</small><b class:bad={stats.gaps > 0}>{stats.gaps}</b>
        </div>
        <div>
          <small>{$t('Замеры с замечаниями')}</small><b class:bad={stats.unhealthy > 0}>
            {stats.unhealthy} / {stats.samples}
          </b>
        </div>
      </div>
      {#each result.mode === 'Sandbox' ? [72, 168] : [72] as hours}
        <div class="duration">
          <span>{hours} {$t('ч')}</span><progress
            max={hours * 3600}
            value={Math.min(stats.longest, hours * 3600)}
          ></progress><span>
            {$format.num(Math.min(100, Math.floor(stats.longest / (36 * hours))), 0)}%
          </span>
        </div>
      {/each}
      <p>
        {$t('Актуальные котировки')} · {stats.fresh} / {stats.samples} · {$t('Проблемы с потоком')} · {stats.unavailable}
        · {$t('Требуется сверка')} · {stats.reviews}
      </p>
      <p>
        {$t(
          'Замеры раз в минуту. Между замерами возможны пропуски событий. Продолжительность серии не даёт допуска к Live.',
        )}
      </p>
      <div class="groups">
        {#each Object.keys(stats.groups) as name}
          {@const group = stats.groups[name]}
          <div class="group">
            <h3>{$t(groups[name])} · {group.count}</h3>
            <table>
              <thead><tr><th></th><th>{$t('Среднее')}</th><th>{$t('Пик')}</th></tr></thead>
              <tbody>
                {#each Object.entries(metrics) as [key, title]}
                  {@const m = group[key]}
                  <tr>
                    <th>{$t(title)}</th><td>{m ? $format.num(m.total / m.n) : '—'}</td><td>
                      {m ? $format.num(m.peak) : '—'}
                    </td>
                  </tr>
                {/each}
              </tbody>
            </table>
          </div>
        {/each}
      </div>
    {:else}<p>{$t('Замеров пока нет. Для запущенного узла обновите отчёт через минуту.')}</p>{/if}
  {/if}
</section>

<style>
  .observation {
    margin: 14px 0;
    min-width: 0;
    overflow-wrap: anywhere;
  }
  h2 {
    margin: 0 auto 0 0;
  }
  select {
    min-width: 0;
    max-width: 100%;
  }
  .checks,
  .groups {
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(min(158px, 100%), 1fr));
    gap: 10px;
    margin: 12px 0;
  }
  .checks div,
  .group {
    background: #ffffff05;
    border: 1px solid #ffffff14;
    border-radius: 8px;
    padding: 12px;
    min-width: 0;
  }
  b {
    display: block;
    margin-top: 6px;
    color: #00dbc1;
  }
  .bad {
    color: #ffd08c;
  }
  .groups {
    grid-template-columns: repeat(auto-fit, minmax(min(350px, 100%), 1fr));
  }
  .duration {
    display: grid;
    grid-template-columns: 60px 1fr 54px;
    gap: 8px;
    align-items: center;
    margin: 10px 0;
    font-size: 12px;
  }
  progress {
    width: 100%;
    height: 6px;
    accent-color: #00dbc1;
  }
  table {
    font-size: 12px;
    border-collapse: collapse;
    width: 100%;
    font-variant-numeric: tabular-nums;
  }
  th,
  td {
    padding: 7px 2px;
    text-align: right;
    border-bottom: 1px solid #ffffff12;
  }
  tbody th {
    text-align: left;
    font-weight: 450;
  }
  h3 {
    margin: 0 0 6px;
  }
</style>
