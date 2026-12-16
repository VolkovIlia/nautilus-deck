<script lang="ts">
  import { t } from './i18n'
  type Build = {
    status: 'verified' | 'legacy' | 'external' | 'invalid' | 'changed'
    revision?: string
    binary?: string
    manifest?: string
  }
  export let build: Build
  export let historical = false
  $: labels = {
    verified: $t('Контрольные суммы совпадают'),
    legacy: $t('Старая копия без схемы PostgreSQL'),
    external: $t('Внешняя сборка без фиксации версии'),
    invalid: $t('Проверка файлов не пройдена'),
    changed: $t('Файлы изменились после запуска API'),
  }
  $: failed = ['invalid', 'changed'].includes(build.status)
</script>

<section class:panel={!historical} class:process-metrics={!historical} class="build">
  <h3>{historical ? $t('Сборка при запуске') : $t('Сборка движка')} · MOEX / T-Bank</h3>
  <div class="summary">
    <strong class:teal={build.status === 'verified'} class:red={failed}>{labels[build.status]}</strong>
    {#if build.revision}<code>Git · {build.revision.slice(0, 12)}</code>{/if}
  </div>
  {#if failed}
    <p class="warning">
      {$t('Новые запуски на этом движке заблокированы. Проверьте копию на сервере и перезапустите API.')}
    </p>
  {:else if build.manifest}
    <details>
      <summary>{$t('Идентификаторы сборки')}</summary>
      <div>{$t('Исходная ревизия')}<code>{build.revision}</code></div>
      <div>{$t('Нативная библиотека')} · SHA-256<code>{build.binary}</code></div>
      <div>{$t('Список файлов')} · SHA-256<code>{build.manifest}</code></div>
    </details>
  {/if}
</section>

<style>
  .build {
    min-width: 0;
    margin-bottom: 16px;
  }
  .summary {
    display: flex;
    flex-wrap: wrap;
    gap: 8px 18px;
    font-size: 13px;
    align-items: center;
  }
  strong {
    font-weight: 550;
  }
  details {
    font-size: 13px;
    color: #a6a7b3;
    margin-top: 12px;
  }
  summary {
    cursor: pointer;
    padding: 5px 0;
  }
  details div {
    margin: 12px 0 0;
  }
  code {
    display: block;
    color: #dbdce2;
    font:
      12px/1.6 'IBM Plex Mono',
      monospace;
    overflow-wrap: anywhere;
    user-select: all;
  }
</style>
