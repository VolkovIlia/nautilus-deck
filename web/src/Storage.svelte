<script lang="ts">
  import { HardDrive, RefreshCw } from '@lucide/svelte'
  import { t, format, message } from './i18n'
  export let api: any
  export let capacity: any
  let report: any,
    busy = false,
    error = '',
    names: Record<string, string>
  $: names = {
    database: $t('База панели и журналы SQLite'),
    profiles: $t('Профили и журналы брокера'),
    catalogs: $t('Каталоги Parquet'),
    runs: $t('Файлы запусков'),
    other: $t('Остальные файлы'),
  }
  $: keys = Object.keys(names).sort((a, b) => (report ? report.groups[b] - report.groups[a] : 0))
  $: sum = report ? keys.reduce((total, k) => total + report.groups[k], 0) : 0
  $: bytes = (value: number) => {
    const i = value < 1024 ? 0 : Math.min(4, Math.floor(Math.log(value) / Math.log(1024)))
    return $format.num(value / 1024 ** i, i ? 2 : 0) + ' ' + ['B', 'KiB', 'MiB', 'GiB', 'TiB'][i]
  }
  async function measure() {
    if (busy) return
    busy = true
    error = ''
    try {
      report = await api('storage')
    } catch (e) {
      error = String(e)
    } finally {
      busy = false
    }
  }
</script>

<section class="panel storage">
  <div class="row wrap">
    <HardDrive size={19} class="teal" />
    <h2>{$t('Хранилище')}</h2>
    <div class="spacer"></div>
    <button disabled={busy} on:click={measure}>
      <RefreshCw size={15} />{busy ? $t('Подождите…') : $t('Измерить объём')}
    </button>
  </div>
  {#if capacity.free != null}
    <div class="row wrap free" class:red={capacity.warning}>
      {$t('Свободный диск')} <b>{bytes(capacity.free)} / {bytes(capacity.total)}</b>
    </div>
    <progress aria-label={$t('Свободный диск')} value={capacity.free} max={capacity.total}></progress>
  {:else}
    <p class="warning">{$t('Не удалось проверить хранилище.')}</p>
  {/if}
  <p>
    {capacity.reserve
      ? $t('Порог защиты диска') + ' · ' + $format.num(capacity.reserve, 0) + ' MiB'
      : $t('Автоматическая защита диска выключена.')}
  </p>
  {#if error}<p class="red">{$message(error)}</p>{/if}
  {#if report}
    <div class="row wrap caption">
      <strong>DECK_HOME · {bytes(sum)}</strong>
      <span>{$t('Файлов')} · {$format.num(report.files, 0)}</span>
      <span>{$format.date(report.at)} {$format.clock(report.at)} MSK</span>
    </div>
    {#each keys as key}
      <div class="part">
        <span>{names[key]}</span>
        <span class="meter">
          <span style:width={(100 * report.groups[key]) / Math.max(1, sum) + '%'}></span>
        </span>
        <strong>{bytes(report.groups[key])}</strong>
      </div>
    {/each}
    {#if report.skipped || report.truncated}<p class="warning">
        {$t('Подсчёт неполный. Проверка ограничена по времени и числу файлов, ссылки пропускаются.')}
      </p>{/if}
    <p>{$t('Размеры файлов без внешней базы PostgreSQL. Результат сохраняется на 15 секунд.')}</p>
  {/if}
</section>

<style>
  .storage {
    margin-bottom: 16px;
  }
  h2 {
    margin: 0;
  }
  .free,
  .caption {
    margin-top: 18px;
    font-size: 13px;
  }
  .free {
    justify-content: space-between;
  }
  progress {
    width: 100%;
    height: 6px;
    margin-top: 7px;
    accent-color: var(--teal);
  }
  .caption {
    color: #aaaab6;
    justify-content: space-between;
    margin-bottom: 8px;
  }
  .part {
    display: grid;
    grid-template-columns: minmax(0, 1.3fr) 1fr 100px;
    align-items: center;
    gap: 15px;
    padding: 10px 0;
    border-top: 1px solid #ffffff12;
    font-size: 13px;
  }
  strong {
    font-family: var(--mono);
    font-weight: 500;
    color: #eee;
    text-align: right;
  }
  .meter {
    height: 5px;
    border-radius: 4px;
    background: #303036;
    overflow: hidden;
  }
  .meter span {
    display: block;
    height: 100%;
    background: var(--teal);
  }
  @media (max-width: 600px) {
    .part {
      grid-template-columns: 1fr auto;
      gap: 7px;
    }
    .meter {
      grid-column: 1/-1;
      grid-row: 2;
    }
  }
</style>
