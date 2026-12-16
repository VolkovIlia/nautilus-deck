<script lang="ts">
  import { format } from './i18n'
  export let labels: Record<string, string>
  export let values: Record<string, number>
  export let next: Record<string, number> | undefined = undefined
  export let heading: string
  export let target = ''
</script>

<table class="limits">
  <thead>
    <tr>
      <th></th><th scope="col">{heading}</th>{#if next}<th scope="col">{target}</th>{/if}
    </tr>
  </thead>
  <tbody>
    {#each Object.keys(labels) as field}
      <tr class:changed={next && next[field] !== values[field]}>
        <th scope="row">{labels[field]}</th>
        <td>{$format.num(values[field], 0)}</td>
        {#if next}<td>{$format.num(next[field], 0)}</td>{/if}
      </tr>
    {/each}
  </tbody>
</table>

<style>
  table {
    width: 100%;
    border-collapse: collapse;
    font-size: 13px;
    margin: 12px 0;
  }
  th,
  td {
    padding: 10px 4px;
    text-align: right;
    border-bottom: 1px solid #ffffff16;
  }
  th {
    font-size: 12px;
    color: #acadb6;
    font-weight: 500;
  }
  tbody th {
    text-align: left;
  }
  td {
    font-variant-numeric: tabular-nums;
    overflow-wrap: anywhere;
  }
  .changed td:last-child {
    color: #ffcb6b;
    font-weight: 700;
  }
  @media (max-width: 500px) {
    th,
    td {
      padding: 9px 2px;
      font-size: 11px;
    }
    thead th:first-child {
      width: 36%;
    }
  }
</style>
