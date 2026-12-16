<script lang="ts">
  import { format, t } from './i18n'
  import { onMount } from 'svelte'
  import {
    createChart,
    AreaSeries,
    CandlestickSeries,
    ColorType,
    LineStyle,
    createSeriesMarkers,
  } from 'lightweight-charts'
  export let lines = '[]'
  export let keepRange = false
  export let rows: any[] = []
  export let candles = false
  export let fills: any[] = []
  export let height = 235
  export let precision = 2
  let el: HTMLElement, chart: any, series: any, markers: any
  onMount(() => {
    chart = createChart(el, {
      autoSize: true,
      layout: {
        background: { type: ColorType.Solid, color: 'transparent' },
        textColor: '#92939e',
        fontFamily: 'IBM Plex Mono',
        fontSize: 11,
      },
      grid: { vertLines: { visible: false }, horzLines: { color: '#303034', style: LineStyle.Dashed } },
      timeScale: { borderVisible: false, timeVisible: true, secondsVisible: false },
      rightPriceScale: { borderVisible: false, scaleMargins: { top: 0.1, bottom: 0.1 } },
    })
    series = chart.addSeries(candles ? CandlestickSeries : AreaSeries, {
      lineColor: '#00d8be',
      lineWidth: 2,
      topColor: 'rgba(0,207,174,.34)',
      bottomColor: 'rgba(0,207,174,0)',
      upColor: '#00cfbe',
      downColor: '#fb7584',
      borderVisible: false,
      wickUpColor: '#00cfbe',
      wickDownColor: '#fb7584',
      priceLineVisible: false,
      lastValueVisible: false,
    })
    markers = createSeriesMarkers(series, [])
    return () => chart.remove()
  })
  $: if (chart && series) {
    series.applyOptions({ priceFormat: { type: 'price', precision, minMove: 10 ** -precision } })
    chart.applyOptions({
      localization: {
        locale: $format.locale,
        priceFormatter: (price: number) => $format.num(price, precision),
      },
    })
  }
  let rendered: any[] = []
  let fitted = false
  function redraw(target: any, raw: string, translate: (text: string) => string) {
    rendered.forEach((line) => target.removePriceLine(line))
    rendered = JSON.parse(raw).map((level: { price: string; side: string; count: number }) => {
      const buy = level.side === 'BUY'
      const title = translate(buy ? 'Покупка' : 'Продажа') + (level.count > 1 ? ' ×' + level.count : '')
      return target.createPriceLine({
        price: Number(level.price),
        color: buy ? '#00cfbe' : '#ff8294',
        lineWidth: 2,
        lineStyle: LineStyle.Dashed,
        axisLabelVisible: true,
        title,
      })
    })
  }
  $: if (series) redraw(series, lines, $t)
  $: if (series && rows) {
    series.setData(rows)
    markers.setMarkers(
      fills.map((x) => ({
        time: x.time,
        position: x.side === 'BUY' ? 'belowBar' : 'aboveBar',
        color: x.side === 'BUY' ? '#00cfbe' : '#ff8294',
        shape: x.side === 'BUY' ? 'arrowUp' : 'arrowDown',
        text: x.side,
      })),
    )
    if (!keepRange || !fitted) chart.timeScale().fitContent()
    fitted = rows.length > 0
  }
</script>

<div bind:this={el} style:height={height + 'px'}></div>
