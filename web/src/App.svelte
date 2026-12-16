<script lang="ts">
  import { matchLevels, priceLines } from './depth'
  import StrategyHistory from './StrategyHistory.svelte'
  import Depth from './Depth.svelte'
  import AccountStatus from './AccountStatus.svelte'
  import { cashRows, portfolioNumber, positionRow, positionResult } from './portfolio'
  import ConnectionWarning from './ConnectionWarning.svelte'
  import { age, connectionHealth, retryDelay, stateTimeout, streamTimeout } from './connection'
  import { unconfirmedCommands } from './unconfirmed'
  import { restoreSnapshot } from './updates'
  import Evaluation from './Evaluation.svelte'
  import Replay from './Replay.svelte'
  import { linkedOrder, signal, submitted } from './evaluation'
  import { commandReason, message, t, toggleLanguage, language, format } from './i18n'
  import { onMount, tick } from 'svelte'
  import {
    History,
    FlaskConical,
    ArrowUpRight,
    ArrowDownRight,
    ChevronRight,
    ChevronDown,
    Plus,
    Menu,
    X,
    Play,
    Copy,
    BookOpen,
    LogOut,
    RefreshCw,
    ShieldAlert,
    Pause,
    Square,
    Radio,
    Activity,
    SlidersHorizontal,
    Bot,
    Check,
    ChartNoAxesCombined,
    Clock3,
    Download,
    KeyRound,
    Globe,
    Ellipsis,
    Layers,
    TriangleAlert,
    CircleDot,
  } from '@lucide/svelte'
  import { icons, nav, formats, money, wave, sample, demoPositions, tips } from './data'
  import Observation from './Observation.svelte'
  import Alerts from './Alerts.svelte'
  import Storage from './Storage.svelte'
  import Limits from './Limits.svelte'
  import Chart from './Chart.svelte'
  import Compare from './Compare.svelte'
  import OrderArchive from './OrderArchive.svelte'
  import Orders from './Orders.svelte'
  import { tradePreview } from './executions'
  import RobotOrders from './RobotOrders.svelte'
  import Reconcile from './Reconcile.svelte'
  import Sandbox from './Sandbox.svelte'
  import Cache from './Cache.svelte'
  import Commands from './Commands.svelte'
  import Owner from './Owner.svelte'
  import Feed from './Feed.svelte'
  import Workspace from './Workspace.svelte'
  import { accountScope, runAccount, executionLabel, robotLabel, selectedRuns } from './scope'
  import Engine from './Engine.svelte'
  import { canPrice, projectFeed, startupLabels, waitingForStart } from './feed'
  import Backup from './Backup.svelte'
  import { protocol } from './connection'
  export let incompatible: () => void
  export let lock: () => void
  export let signOut: () => void
  let state: any,
    code = '',
    error = '',
    toast = '',
    busy = false,
    snapshotOk = false,
    push = false
  let page = 0,
    modal = '',
    drawer = false,
    now = Date.now() / 1000
  let span = 2,
    step = 0,
    focusId = '',
    draft: any = {},
    risk: any = {},
    key: any = {},
    connection = '',
    account = '',
    portfolio: any,
    market: any,
    ticker = 'SBER'
  function watchlist(): string[] {
    try {
      const list = JSON.parse(localStorage.watchlist || 'null')
      if (Array.isArray(list) && list.every((item) => typeof item === 'string')) return list
    } catch {
      /* Storage unavailable or damaged. */
    }
    return ['SBER', 'GAZP', 'LKOH']
  }
  let favorites = watchlist()
  let rules: any
  $: rules = {
    '': $t('Из шаблона'),
    above: $t('EMA быстрая > медленной'),
    below: $t('EMA быстрая < медленной'),
    oversold: 'RSI < 30',
    recovered: 'RSI ≥ 55',
    breakout: $t('Цена выше канала'),
    crossdown: $t('Цена ниже EMA'),
  }
  let form: any = {},
    operation = '',
    review = '',
    qty = 10,
    price = '',
    order = '',
    confirm = '',
    query = '',
    tab = 'curve',
    selected = 0
  let socket: WebSocket,
    timer: any,
    lastAttempt = -Infinity,
    disposed = false,
    syncing = false
  let labels: any
  $: labels = {
    order: $t('Макс. заявка, шт.'),
    position: $t('Макс. позиция, шт.'),
    loss: $t('Дневной убыток, ₽'),
    purchase: $t('Макс. покупка, ₽'),
    gross: $t('Общая экспозиция, ₽'),
  }
  let riskBase: any = {},
    launchRisk: any = {}
  function resetLimits(saved: any) {
    riskBase = { ...saved }
    risk = { ...saved }
  }
  function differs(a: any, b: any) {
    return Object.keys(a).some((k) => a[k] !== b?.[k])
  }
  $: editConflict = page === 7 && differs(riskBase, state?.risk)
  $: localPaper =
    modal === 'run' && ['Paper', 'Shadow'].includes(form.mode) && !!providers[conn?.adapter]?.local_feed
  $: launchConflict =
    modal === 'run' &&
    (localPaper || ['Live', 'Sandbox'].includes(form.mode)) &&
    differs(launchRisk, state?.risk)
  $: staleLimits = launchConflict || (modal === 'risk' && editConflict)
  $: invalidLimits =
    Object.keys(labels).some(
      (k) =>
        !Number.isInteger(risk[k]) ||
        risk[k] < 1 ||
        risk[k] > (['order', 'position'].includes(k) ? 10000000 : 10000000000),
    ) ||
    risk.order > risk.position ||
    risk.purchase > risk.gross
  let signals: any
  $: signals = {
    trend: $t('EMA · пересечение'),
    breakout: $t('Donchian · пробой'),
    reversion: $t('RSI · возврат'),
    passive: $t('Купить и удерживать'),
  }
  let actions: any
  $: actions = {
    buy: $t('Купить'),
    sell: $t('Продать'),
    cancel: $t('Отменить заявки'),
    replace: $t('Изменить цену'),
    close: $t('Закрыть позицию'),
    pause: $t('Пауза'),
    resume: $t('Продолжить'),
    stop: $t('Остановить узел'),
    abort: $t('Прервать задание'),
    delete: $t('Удалить ключ'),
  }
  let phases: any
  $: phases = {
    starting: $t('Подключение'),
    running: $t('Работает'),
    paused: $t('Пауза'),
    done: $t('Завершён'),
    failed: $t('Ошибка'),
    unknown: $t('Проверьте счёт'),
    stopped: $t('Остановлен'),
    stale: $t('Нет связи'),
  }
  $: paths = [$t('Рынок'), $t('Индикатор'), $t('Сигнал'), $t('Заявка'), $t('Исполнение')]
  $: menu = nav.map($t)
  $: demo = state?.demo
  $: providers = Object.fromEntries((state?.adapters || []).map((a: any) => [a.id, a]))
  $: selectedProvider = providers[key.adapter]
  $: conn = state?.keys.find((x: any) => x.id === connection)
  $: capabilities = providers[conn?.adapter]?.capabilities || []
  $: historyProvider =
    capabilities.includes('Data') && !['tbank', 'moex'].includes(conn?.adapter)
      ? providers[conn.adapter]
      : null
  $: pickedDataset = datasets.find((row: any) => row.id === form.data)
  $: mismatch =
    modal === 'run' &&
    form.mode === 'Backtest' &&
    pickedDataset &&
    (pickedDataset.symbol !== launchStrategy?.symbol || pickedDataset.venue !== form.venue)
  let pages: number[] = [0],
    report: any,
    datasets: any[] = [],
    resync = false
  const filterFor = (n: number) => (n === 5 ? 'Backtest' : n === 6 ? 'Data' : '')
  $: runs = state?.runs || []
  $: visibleRuns = runs.filter((r: any) => state?.run_page?.includes(r.id))
  $: if (modal !== 'detail') report = null
  function paginate(back: boolean) {
    if (back && pages.length > 1) pages = pages.slice(0, -1)
    else if (!back && state.before && pages.at(-1) !== state.before) pages = [...pages, state.before]
    sync()
  }
  let requestedAt = 0,
    requestedTick = 0,
    lastPush = 0,
    pulseTick = 0,
    clock = performance.now()
  $: activeRuns = runs.some((r: any) => ['running', 'starting', 'paused', 'stale'].includes(r.phase))
  $: elapsed = age(requestedAt, requestedTick, now * 1000, clock)
  $: silence = age(lastPush, pulseTick, now * 1000, clock)
  $: health = connectionHealth(snapshotOk, elapsed, activeRuns, push, silence)
  $: online = health.online
  $: emergency = modal === 'command' && ['pause', 'cancel', 'stop'].includes(operation)
  $: canSend = online || (emergency && health.snapshot)
  $: live = runs
    .filter(
      (x: any) =>
        !['Data', 'Backtest'].includes(x.mode) &&
        ['running', 'paused', 'stale', 'starting'].includes(x.phase),
    )
    .map((r: any) => projectFeed(r, elapsed, online))
  $: realNodes = live.filter((r: any) => r.mode === 'Live')
  let archiveScope = 'all'
  let archiveStrategy: { id: string; name: string; version: number } | null = null
  function showArchive(target: string, strategy: typeof archiveStrategy = null) {
    archiveStrategy = strategy
    archiveScope = target
    open('archive')
  }
  let scope = 'all'
  $: selectedAccount = accountScope(conn, account)
  $: shown = selectedRuns(live, scope, selectedAccount)
  $: compareVisible =
    scope === 'all' ||
    (!!selectedAccount &&
      (scope === selectedAccount || shown.some((r: any) => runAccount(r) === selectedAccount)))
  $: connected = shown.filter((r: any) => r.mode !== 'Training')
  $: overviewBots = shown.length
    ? shown.map((node: any) => ({ node, strategy: node.strategy }))
    : (state?.strategies || []).slice(0, 3).map((strategy: any) => ({ node: null, strategy }))
  $: training = shown.find((r: any) => r.mode === 'Training')
  let inspectedRun = '',
    inspectedOrder = ''
  $: inspected = live.find((r: any) => r.id === inspectedRun)
  function inspectOrder(node: any, id: string) {
    inspectedRun = node.id
    inspectedOrder = id
    open('node-orders')
  }
  $: focused = live.find((r: any) => r.id === focusId) || runs.find((r: any) => r.id === focusId)
  $: current =
    modal === 'detail' && report?.id === focusId
      ? report
      : !modal && [0, 1, 4].includes(page) && scope !== 'all'
        ? shown.find((r: any) => r.id === focusId) || shown[0]
        : focused || live[0] || visibleRuns[0] || runs[0]
  function stoppedExposure(run: any) {
    return run.phase === 'stopped' && (run.orders?.length > 0 || Number(run.units ?? 0) !== 0)
  }
  $: problems = runs.filter(
    (r: any) =>
      state.broker_heads.includes(r.id) &&
      (r.recovery ||
        r.expired ||
        ['failed', 'unknown', 'stale'].includes(r.phase) ||
        stoppedExposure(r)),
  )
  $: tests = visibleRuns.filter((x: any) => x.mode === 'Backtest')
  $: positions = demo
    ? demoPositions
    : (portfolio?.positions || []).filter((p: any) => p.instrumentType !== 'currency').map(positionRow)
  let balanceBusy = false,
    balanceFailure = '',
    balanceWall = 0,
    balanceTick = 0
  $: balanceStale =
    !!portfolio && (!health.snapshot || age(balanceWall, balanceTick, now * 1000, clock) >= 65000)
  $: knownPositions = demo || Array.isArray(portfolio?.positions)
  $: chart = demo ? sample(span) : []
  $: capital = demo ? 1248530.42 : portfolio ? money(portfolio.totalAmountPortfolio) : null
  $: delta = demo ? Number(capital) - chart[0].value : money(portfolio?.dailyYield)
  $: result = current?.result
  $: assessment = current?.evaluation
  $: matched = linkedOrder(current, assessment)
  $: activeStrategy = current?.strategy || state?.strategies[selected]
  $: pulse =
    demo && !current
      ? [
          $format.num(315.82) + ' ₽',
          'EMA 8 > EMA 32',
          $t('Покупка · 20 шт.'),
          $t('Лимитная · 315,80 ₽'),
          $t('20 из 20 шт.'),
        ]
      : [
          assessment
            ? $format.decimal(assessment.close)
            : current?.bid
              ? $format.decimal(current.bid)
              : null,
          assessment &&
            'EMA ' + $format.num(assessment.ema_fast, 3) + ' / ' + $format.num(assessment.ema_slow, 3),
          assessment && signal(assessment, $t),
          assessment?.reason === 'submitted' ? submitted(assessment, $t) : null,
          matched ? matched.filled + ' / ' + matched.qty : null,
        ]
  function notify(s: string) {
    toast = s
    clearTimeout(timer)
    timer = setTimeout(() => (toast = ''), 3700)
  }
  const controller = new AbortController()
  let deadline = Infinity
  let expiry: ReturnType<typeof setTimeout>
  function checkDeadline() {
    if (!disposed && Date.now() >= deadline) lock()
  }
  const bookmarks = unconfirmedCommands()
  let uncertain = bookmarks.list()
  function dismissCommand(id: string) {
    bookmarks.forget(id)
    uncertain = uncertain.filter((item) => item !== id)
  }
  function nodeCommand(body: any) {
    return (
      body?.run &&
      ['buy', 'sell', 'close', 'replace', 'cancel', 'resume', 'pause', 'stop'].includes(body.op)
    )
  }
  async function api(endpoint: string, body?: any, versions?: string) {
    if (disposed || Date.now() >= deadline) {
      checkDeadline()
      return
    }
    const started = Date.now()
    const track = nodeCommand(body)
    if (track) bookmarks.begin(body.id)
    let r = await fetch('/api/v1/' + endpoint, {
      headers: {
        'X-Deck-Protocol': protocol.version,
        ...(versions ? { 'X-Deck-State': versions } : {}),
        ...(body ? { 'Content-Type': 'application/json' } : {}),
      },
      signal:
        endpoint.startsWith('state?') || endpoint.startsWith('strategy-versions?')
          ? AbortSignal.any([controller.signal, AbortSignal.timeout(stateTimeout)])
          : endpoint.startsWith('portfolio?') || endpoint.startsWith('market?')
            ? AbortSignal.any([controller.signal, AbortSignal.timeout(25000)])
            : nodeCommand(body) || body?.op === 'alert_test'
              ? AbortSignal.any([controller.signal, AbortSignal.timeout(12000)])
              : controller.signal,
      ...(body ? { method: 'POST', body: JSON.stringify(body) } : {}),
    })
    if (r.status === 401) {
      if (!disposed) lock()
      return
    }
    if (disposed) return
    const peer = r.headers.get('X-Deck-Protocol')
    if (
      (peer !== null || (r.ok && (endpoint.startsWith('state?') || endpoint === 'command'))) &&
      peer !== protocol.version
    ) {
      incompatible()
      controller.abort()
      throw Error('Версия панели устарела. Обновите страницу перед отправкой команды.')
    }
    const ttl = r.headers.get('X-Deck-Session-Ms')
    if (ttl !== null) {
      deadline = Math.min(deadline, started + Number(ttl))
      clearTimeout(expiry)
      if (Date.now() >= deadline) {
        lock()
        return
      }
      expiry = setTimeout(lock, deadline - Date.now())
    }
    if (nodeCommand(body) && r.status >= 500) throw new TypeError('HTTP ' + r.status)
    let j = await r.json().catch(() => {
      if (
        nodeCommand(body) ||
        endpoint.startsWith('strategy-versions?') ||
        endpoint.startsWith('state?') ||
        endpoint.startsWith('portfolio?') ||
        endpoint.startsWith('market?')
      )
        throw new TypeError('JSON')
      return {}
    })
    if (track) {
      if (disposed) return
      if (peer !== protocol.version || (r.ok ? j?.phase !== 'sent' : !j?.detail))
        throw new TypeError('Unconfirmed command')
      bookmarks.forget(body.id)
    }
    if (!r.ok) throw Error(j.detail || $t('Нет ответа •') + ' ' + r.status)
    return j
  }
  async function sync() {
    if (disposed) return
    if (syncing) {
      resync = true
      return
    }
    syncing = true
    lastAttempt = performance.now()
    try {
      const wanted = modal === 'detail' && !report ? focusId : ''
      const kind = filterFor(page)
      const before = pages.at(-1)
      const requested = Date.now()
      const endpoint =
        'state?' + new URLSearchParams({ detail: wanted, kind, before: String(before), compact: '1' })
      const base = state
      let update = await api(endpoint, undefined, base?._versions)
      if (!update || disposed) return
      let s = restoreSnapshot(update, base)
      if (!s) {
        update = await api(endpoint)
        if (!update || disposed) return
        s = restoreSnapshot(update, null)
        if (!s) throw Error('Invalid state response')
      }
      if (
        kind !== filterFor(page) ||
        pages.at(-1) !== before ||
        (modal === 'detail' && !report && wanted !== focusId)
      ) {
        resync = true
        return
      }
      if (wanted && modal === 'detail' && focusId === wanted) {
        const full = s.runs.find((r: any) => r.id === wanted)
        if (full && ['done', 'failed', 'stopped', 'unknown'].includes(full.phase)) report = full
      }
      if (!state) resetLimits(s.risk)
      const previousRevision = conn?.revision
      requestedAt = requested
      requestedTick = lastAttempt
      snapshotOk = true
      state = s
      if (!s.keys.some((c: any) => c.id === connection)) selectKey(s.keys[0]?.id || '')
      else if (s.keys.find((c: any) => c.id === connection)?.revision !== previousRevision)
        selectKey(connection)
      else if (
        account &&
        !s.keys.find((c: any) => c.id === connection).accounts.some((a: any) => a.id === account)
      )
        selectKey(connection)
      if (!socket || socket.readyState >= WebSocket.CLOSING) connect()
    } catch (e) {
      snapshotOk = false
      if (!state) error = String(e)
    } finally {
      syncing = false
      if (resync && !disposed) {
        resync = false
        setTimeout(sync, 0)
      }
    }
  }
  function markPulse() {
    lastPush = Date.now()
    pulseTick = performance.now()
  }
  function connect() {
    const ws = new WebSocket(
      (location.protocol === 'https:' ? 'wss://' : 'ws://') + location.host + '/api/v1/stream',
    )
    socket = ws
    push = false
    markPulse()
    ws.onmessage = () => {
      if (disposed || ws !== socket || ws.readyState !== WebSocket.OPEN) return
      markPulse()
      push = true
      sync()
    }
    ws.onclose = (event) => {
      if (disposed || ws !== socket) return
      push = false
      if (event.code === 4401) lock()
    }
  }
  function monitor() {
    now = Date.now() / 1000
    clock = performance.now()
    if (disposed || Date.now() >= deadline) return checkDeadline()
    if (
      autoMarket &&
      page === 3 &&
      !modal &&
      !document.hidden &&
      !marketBusy &&
      health.snapshot &&
      clock - marketAttempt >= 15000
    )
      quote()
    const silent = age(lastPush, pulseTick, now * 1000, clock) >= streamTimeout
    if (silent && socket && socket.readyState < WebSocket.CLOSING) {
      push = false
      socket.close()
    }
    if (
      !syncing &&
      clock - lastAttempt >= retryDelay &&
      (!push ||
        !snapshotOk ||
        silent ||
        (activeRuns && age(requestedAt, requestedTick, now * 1000, clock) >= 5000))
    )
      sync()
  }
  function wake() {
    if (!document.hidden) {
      monitor()
      if (
        account &&
        !balanceBusy &&
        (!portfolio || age(balanceWall, balanceTick, Date.now(), performance.now()) >= 30000)
      )
        balance()
      if (!syncing) sync()
    }
  }
  function offline() {
    snapshotOk = push = false
    socket?.close()
  }
  onMount(() => {
    document.addEventListener('visibilitychange', wake)
    window.addEventListener('online', wake)
    window.addEventListener('offline', offline)
    sync()
    const t = setInterval(monitor, 1000)
    const p = setInterval(() => {
      if (account && !document.hidden && !balanceBusy) balance()
    }, 30000)
    return () => {
      disposed = true
      controller.abort()
      clearTimeout(timer)
      clearTimeout(expiry)
      document.removeEventListener('visibilitychange', wake)
      window.removeEventListener('online', wake)
      window.removeEventListener('offline', offline)
      clearInterval(p)
      clearInterval(t)
      socket?.close()
    }
  })
  let commandFilter = ''
  function inspectCommands(id: string) {
    go(8)
    commandFilter = id
    window.scrollTo(0, 0)
  }
  function go(i: number) {
    commandFilter = ''
    if (page === 3 && i !== 3) clearQuote()
    if (i === 4 && account) balance()
    const resetPage = filterFor(page) !== filterFor(i) || pages.length > 1
    page = i
    pages = [0]
    if (resetPage) sync()
    drawer = false
    modal = error = ''
    query = ''
    if (i === 7) resetLimits(state.risk)
    if (i === 3 && capabilities.includes('Market')) quote()
  }
  function fitDialog(node: HTMLElement, screen: string) {
    const viewport = window.visualViewport
    const root = document.documentElement
    const resize = () => {
      // The visible part of an embedded browser can be shorter than its layout viewport.
      if (viewport && viewport.scale === 1 && viewport.height > 0) {
        node.style.setProperty('--visible-height', viewport.height + 'px')
        node.style.setProperty('--visible-top', viewport.offsetTop + 'px')
      } else {
        node.style.removeProperty('--visible-height')
        node.style.removeProperty('--visible-top')
      }
    }
    root.classList.add('dialog-open')
    resize()
    viewport?.addEventListener('resize', resize)
    viewport?.addEventListener('scroll', resize)
    return {
      update(next: string) {
        if (screen !== next) {
          screen = next
          tick().then(() => node.querySelector('.dialog')?.scrollTo(0, 0))
        }
      },
      destroy() {
        viewport?.removeEventListener('resize', resize)
        viewport?.removeEventListener('scroll', resize)
        root.classList.remove('dialog-open')
      },
    }
  }
  function open(s: string) {
    if (s !== 'key' && key.token) key.token = ''
    error = code = confirm = ''
    modal = s
    drawer = false
  }
  function inspectAccount(r: any) {
    const key = state.keys.find(
      (k: any) =>
        k.adapter === 'tbank' &&
        k.env === (r.mode === 'Live' ? 'production' : 'sandbox') &&
        k.accounts.some((a: any) => a.id === r.account),
    )
    if (!key) {
      go(9)
      notify($t('Выберите подключение для этого счёта'))
      return
    }
    switchAccount(key.id, r.account)
    page = 4
    pages = [0]
    modal = error = ''
    window.scrollTo(0, 0)
    sync()
  }
  function switchAccount(id: string, preferred: string) {
    selectKey(id, preferred)
    scope =
      accountScope(
        state.keys.find((k: any) => k.id === id),
        preferred,
      ) || 'all'
  }
  function filterNodes(next: string) {
    const target = live.find((r: any) => 'run:' + r.id === next)
    if (target && runAccount(target) && runAccount(target) !== selectedAccount) {
      const key = state.keys.find(
        (k: any) =>
          accountScope(k, target.account) === runAccount(target) &&
          k.accounts.some((a: any) => a.id === target.account),
      )
      if (key) selectKey(key.id, target.account)
    }
    scope = next
  }
  function selectKey(id: string, preferred = '') {
    balanceSequence++
    connection = id
    const selected = state?.keys.find((k: any) => k.id === id)
    account = state?.adapters
      .find((a: any) => a.id === selected?.adapter)
      ?.capabilities.includes('Portfolio')
      ? preferred || selected?.accounts[0]?.id || ''
      : ''
    clearQuote()
    portfolio = null
    balanceFailure = ''
    balanceBusy = false
    if (page === 9) scope = accountScope(selected, account) || 'all'
    if (account) balance()
  }
  async function balance() {
    if (!account) return
    const stamp = ++balanceSequence
    const wall = Date.now(),
      tick = performance.now()
    balanceBusy = true
    balanceFailure = ''
    try {
      const b = await api('portfolio?' + new URLSearchParams({ connection, account }))
      if (stamp !== balanceSequence || !account || disposed) return
      if (
        !b?.observed ||
        portfolioNumber(b.totalAmountPortfolio) == null ||
        (b.positions != null &&
          (!Array.isArray(b.positions) || b.positions.some((p: any) => !p || typeof p !== 'object')))
      )
        throw Error('Некорректный ответ по счёту')
      balanceWall = wall
      balanceTick = tick
      portfolio = b
    } catch (e) {
      if (stamp === balanceSequence && account && !disposed) {
        portfolio = null
        balanceFailure =
          e instanceof DOMException && e.name === 'TimeoutError'
            ? 'Истекло время ожидания данных счёта'
            : String(e)
      }
    } finally {
      if (stamp === balanceSequence) balanceBusy = false
    }
  }
  let quoteSequence = 0,
    balanceSequence = 0
  let marketBusy = false,
    marketFailure = '',
    marketWall = 0,
    marketTick = 0,
    marketAttempt = 0,
    autoMarket = false
  $: marketAge =
    age(marketWall, marketTick, now * 1000, clock) +
    (market?.book?.event ? Math.max(0, market.started - market.book.event) * 1000 : 0)
  $: marketStale = !health.snapshot || marketAge >= 15000
  function clearQuote() {
    quoteSequence++
    market = null
    marketBusy = autoMarket = false
    marketFailure = ''
  }
  async function quote() {
    if (page !== 3 || !capabilities.includes('Market')) return
    const symbol = ticker.trim().toUpperCase()
    if (market?.symbol !== symbol) market = null
    const seq = ++quoteSequence
    const wall = Date.now(),
      tick = performance.now()
    marketAttempt = tick
    marketBusy = true
    marketFailure = ''
    try {
      const result = await api('market?' + new URLSearchParams({ connection, symbol }))
      if (seq !== quoteSequence || disposed) return
      if (result?.symbol !== symbol || !Array.isArray(result?.candles))
        throw Error('Некорректный ответ источника котировок')
      marketWall = wall
      marketTick = tick
      market = result
    } catch (e) {
      if (seq === quoteSequence) {
        market = null
        marketFailure =
          e instanceof DOMException && e.name === 'TimeoutError'
            ? 'Истекло время ожидания котировок'
            : String(e)
      }
    } finally {
      if (seq === quoteSequence) marketBusy = false
    }
  }
  async function chooseMarket(value: string) {
    const [id, number] = JSON.parse(value)
    switchAccount(id, number)
    await tick()
    if (connection === id && account === number) quote()
  }
  $: marketChoices = (state?.keys || [])
    .filter((k: any) => providers[k.adapter]?.capabilities.includes('Market'))
    .flatMap((k: any) =>
      (k.accounts.length && providers[k.adapter]?.capabilities.includes('Portfolio')
        ? k.accounts
        : [{ id: '' }]
      ).map((a: any) => ({ key: k, account: a.id, value: JSON.stringify([k.id, a.id]) })),
    )
  $: marketMode =
    conn?.adapter === 'tbank' && account && market?.venue === 'MOEX'
      ? conn.env === 'production'
        ? 'Live'
        : conn.env === 'sandbox'
          ? 'Sandbox'
          : ''
      : ''
  $: depth = market?.book
    ? matchLevels(market.book, live, market.symbol, connection, account, marketMode)
    : null
  $: lines = depth && online && !marketStale ? priceLines(depth.orders) : '[]'
  function changeAdapter(id: string) {
    key = {
      adapter: id,
      env: providers[id].environments[0],
      name: id === 'moex' ? 'MOEX ISS' : '',
      token: '',
    }
  }
  let runTarget = { connection: '', account: '', revision: '' }
  function supports(mode: string, capabilities: string[], conn: any, account: string) {
    if (['Backtest', 'Training'].includes(mode)) return true
    if (!capabilities.includes(mode)) return false
    if (['Sandbox', 'Live'].includes(mode)) {
      return (
        conn?.env === (mode === 'Live' ? 'production' : 'sandbox') &&
        conn.accounts.some(
          (a: any) => a.id === account && a.access === 'ACCOUNT_ACCESS_LEVEL_FULL_ACCESS',
        )
      )
    }
    return true
  }
  let launchChoices: any[] = [],
    candidate: any,
    candidateName = ''
  $: launchStrategy = launchChoices.find((s) => s.id === form.strategy)
  $: staleVersion =
    modal === 'run' &&
    (!launchStrategy ||
      !state?.strategies.some(
        (s: any) => s.id === launchStrategy.id && s.version === launchStrategy.version,
      ))
  function promote(r: any) {
    const { id, strategy, result, venue, engine, fee, data } = r
    candidate = { id, strategy, result, venue, engine, fee, data }
    candidateName = strategy.name.slice(0, 27) + ' · ' + result.fast + '/' + result.slow
    open('promote')
  }
  function run(s = state.strategies[0], mode = 'Backtest', capture: any = null) {
    launchRisk = { ...state.risk }
    launchChoices = [...state.strategies]
    runTarget = { connection, account, revision: conn?.revision || '' }
    let until = new Date(Date.now() + 7 * 86400000).toISOString().slice(0, 10)
    form = {
      engine: state.system.engines.includes('russian') ? 'russian' : 'standard',
      venue: 'MOEX',
      optimize: false,
      manual: false,
      begin: '',
      strategy: s.id,
      mode,
      start: '2026-08-03',
      end: '2026-08-28',
      fee: '0.0005',
      data: '',
      until,
      source: 'MOEX',
    }
    if (mode === 'Data' && historyProvider) {
      form.source = historyProvider.id
      form.venue = historyProvider.venue
      if (form.venue !== 'MOEX') form.engine = 'standard'
    }
    datasets = []
    if (capture) {
      form.engine = capture.engine
      form.venue = capture.venue || 'MOEX'
      form.data = capture.id
      datasets = [{ ...capture, symbol: s.symbol }]
      const warmup = new Date(Date.parse(capture.start) + 14 * 86400000).toISOString().slice(0, 10)
      form.start = warmup < capture.end ? warmup : capture.start
      form.end = capture.end
    }
    open('run')
    if (!demo)
      api('datasets')
        .then((rows) => {
          if (rows && (!capture || rows.some((r: any) => r.id === capture.id))) datasets = rows
        })
        .catch((e) => notify(String(e)))
  }
  let original: any,
    restore = 0
  $: staleHistory =
    modal === 'versions' &&
    !state?.strategies.some((s: any) => s.id === original.id && s.version === original.version)
  function historyFor(s: any) {
    original = s
    restore = 0
    open('versions')
  }
  function edit(s: any, clone = false) {
    draft = s
      ? { ...s, plugin: s.plugin || '' }
      : { name: '', symbol: 'SBER', signal: 'trend', fast: 8, slow: 32, ticks: 0, plugin: '' }
    if (clone) {
      draft.id = ''
      draft.name = draft.name.slice(0, 45) + ' II'
    }
    draft = { allocation: 80, entry: '', exit: '', ...draft }
    open('strategy')
  }
  function detail(r: any, initialTab = 'curve') {
    report = null
    focusId = r.id
    tab = initialTab
    open('detail')
    sync()
  }
  let checkSequence = 0,
    checking = false,
    snapshotCheck: any = null,
    checkTime = 0
  $: recovering =
    modal === 'command' &&
    operation === 'resume' &&
    current?.recovery &&
    ['Sandbox', 'Live'].includes(current.mode)
  $: readyToResume =
    !recovering ||
    (online &&
      !checking &&
      current?.phase === 'paused' &&
      snapshotCheck?.comparison?.run === focusId &&
      snapshotCheck.comparison.wallet?.result === 'same' &&
      snapshotCheck.comparison.recovery_state &&
      snapshotCheck.comparison.recovery_state === current.recovery_state &&
      review === (current.review || '') &&
      Date.now() - checkTime < 60000 &&
      now * 1000 - checkTime < 60000)
  async function checkRecovery(r: any) {
    let seq = ++checkSequence
    checkTime = Date.now()
    snapshotCheck = null
    checking = true
    code = error = ''
    review = r.review || ''
    try {
      const data = await api(
        'portfolio?' + new URLSearchParams({ connection: r.connection, account: r.account }),
      )
      if (seq !== checkSequence || modal !== 'command' || focusId !== r.id) return
      if (data?.comparison?.run === r.id) snapshotCheck = data
      else error = $t('Состояние изменилось. Повторите сверку.')
    } catch (e) {
      if (seq === checkSequence && modal === 'command' && focusId === r.id) error = String(e)
    } finally {
      if (seq === checkSequence) checking = false
    }
  }
  let tradeState = ''
  $: preview =
    modal === 'command' && current && ['buy', 'sell', 'close', 'replace'].includes(operation)
      ? tradePreview(current, operation, order, qty, price)
      : null
  $: tradeChanged =
    preview && (!tradeState || tradeState !== current.trade_state || current.id !== focusId)
  function action(op: string, r: any, o = '') {
    tradeState = r.trade_state || ''
    operation = op
    review = op === 'resume' ? r.review || '' : ''
    order = o
    focusId = r.id
    price = (op === 'sell' || op === 'close' ? r.bid : r.ask) || ''
    if (op === 'replace') price = r.order_log?.find((x: any) => x.id === o)?.price || ''
    qty = Number(r.lot_size) || 10
    open('command')
    checkSequence++
    snapshotCheck = null
    if (op === 'resume' && r.recovery && ['Sandbox', 'Live'].includes(r.mode)) checkRecovery(r)
  }
  $: storageBlocked =
    state?.system.storage?.blocked &&
    (modal === 'run' ||
      (modal === 'command' &&
        current?.mode === 'Live' &&
        ['resume', 'buy', 'sell', 'close', 'replace'].includes(operation)))
  async function submit() {
    const fresh = connectionHealth(
      snapshotOk,
      age(requestedAt, requestedTick, Date.now(), performance.now()),
      activeRuns,
      push,
      age(lastPush, pulseTick, Date.now(), performance.now()),
    )
    if (!fresh.snapshot || (!fresh.stream && !emergency)) return
    if (storageBlocked || tradeChanged || preview?.error) return
    if (busy || !readyToResume || staleLimits) return
    let body: any = { id: crypto.randomUUID(), code }
    if (modal === 'command' && operation !== 'delete' && current?.id !== focusId) {
      error = $t('Узел сменился. Повторно выберите заявку.')
      return
    }
    switch (modal) {
      case 'key':
        body = { ...body, ...key, op: 'key' }
        break
      case 'versions':
        if (!restore || staleHistory) return
        body = {
          ...body,
          op: 'restore_strategy',
          strategy: original.id,
          strategy_version: original.version,
          source_version: restore,
        }
        break
      case 'strategy':
        body = { ...body, config: draft, op: 'strategy' }
        break
      case 'risk':
        if (invalidLimits) return
        body = { ...body, risk, expected_risk: riskBase, op: 'risk' }
        break
      case 'promote':
        body = { ...body, op: 'promote', name: candidateName, run: candidate.id }
        break
      case 'run':
        if (staleVersion || mismatch) return
        if (
          !['Training', 'Backtest'].includes(form.mode) &&
          (connection !== runTarget.connection ||
            account !== runTarget.account ||
            (conn?.revision || '') !== runTarget.revision)
        ) {
          error = $t('Подключение изменилось. Повторно откройте форму запуска.')
          return
        }
        body = {
          ...body,
          ...form,
          ...runTarget,
          strategy_version: launchStrategy.version,
          expected_risk: localPaper || ['Sandbox', 'Live'].includes(form.mode) ? launchRisk : undefined,
          confirm,
          op: 'start',
        }
        if (form.mode === 'Training') {
          Object.assign(body, {
            connection: '',
            account: '',
            data: '',
            begin: '',
            optimize: false,
            venue: 'MOEX',
          })
        } else if (form.mode !== 'Backtest' && !(form.mode === 'Data' && historyProvider)) {
          body.engine = 'russian'
          body.venue = 'MOEX'
        }
        break
      case 'command':
        body = {
          ...body,
          op: operation,
          review,
          recovery_state: recovering ? snapshotCheck.comparison.recovery_state : '',
          run: current?.id || '',
          order,
          qty,
          price: preview?.value || price || '0',
          trade_state: preview ? tradeState : '',
          connection: key.connection || '',
        }
        break
      default:
        return
    }
    busy = true
    error = ''
    try {
      let res = await api('command', body)
      if (!res) return
      modal = ''
      code = ''
      key = {}
      await sync()
      if (body.op === 'risk') resetLimits(body.risk)
      if (body.op === 'promote') go(2)
      if (body.op === 'key' && state?.keys.some((k: any) => k.id === (body.connection || body.id)))
        selectKey(body.connection || body.id)
      if (body.op === 'start') {
        focusId = res.id
        if (!['Data', 'Backtest'].includes(res.mode)) scope = demo ? 'all' : 'run:' + res.id
        if (res.mode === 'Backtest') go(5)
        else if (res.mode === 'Training') go(4)
        else if (res.mode === 'Data') go(6)
        else go(2)
      }
      notify(res.phase === 'sent' ? $t('Отправлено • проверьте ответ узла') : $t('Сохранено'))
    } catch (e) {
      if (nodeCommand(body) && !disposed && (e instanceof TypeError || e instanceof DOMException)) {
        uncertain = bookmarks.list()
        open('')
      } else error = String(e)
      code = ''
    } finally {
      busy = false
    }
  }
  let comparisons: any[] = []
  let fetchingReport = ''
  function unpin(id: string) {
    comparisons = comparisons.filter((r) => r.id !== id)
  }
  async function pin(id: string) {
    if (comparisons.some((r) => r.id === id)) return unpin(id)
    if (fetchingReport || comparisons.length >= 3) return
    fetchingReport = id
    try {
      const data = await api('comparison?' + new URLSearchParams({ run: id }))
      if (data) {
        comparisons = [...comparisons, data]
        await tick()
        if (page === 5 && comparisons.length > 1)
          document.querySelector('.compare')?.scrollIntoView({ block: 'start' })
      }
    } catch (e) {
      notify(String(e))
    } finally {
      fetchingReport = ''
    }
  }
  function download(data: any, name: string) {
    let a = document.createElement('a')
    a.href = URL.createObjectURL(new Blob([JSON.stringify(data, null, 2)], { type: 'application/json' }))
    a.download = name + '.json'
    a.click()
    URL.revokeObjectURL(a.href)
  }
</script>

<svelte:window
  on:keydown={(e) => {
    if (e.key === 'Escape') {
      open('')
      drawer = false
    }
  }}
/>
{#if state}
  {#if drawer}<button class="shade" aria-label={$t('Закрыть меню')} on:click={() => (drawer = false)}
    ></button>{/if}
  <aside class:drawer>
    <div class="brand"><img src="/mark.svg" width="33" alt="" />Nautilus <span>Deck</span></div>
    <nav>
      {#each menu as label, i}
        {#if [0, 5, 9].includes(i)}<small>
            {i === 0 ? $t('Торговля') : i === 5 ? $t('Инструменты') : $t('Управление')}
          </small>{/if}
        <button class:chosen={page === i} on:click={() => go(i)}>
          <svelte:component this={icons[i]} size={18} />{label}
          {#if i === 2}<b class="count">{state.strategies.length}</b>{/if}
        </button>
      {/each}
    </nav>
    <div class="foot">
      <button
        class="plain"
        on:click={() => {
          step = 0
          open('guide')
        }}
      >
        <BookOpen size={18} />{$t('Быстрый старт')}
      </button>
      <div class="health">
        <div><Activity size={17} /> {$t('Сервер')}<i class:off={!online}></i></div>
        <div>RAM <span>{state.system.ram} / {state.system.total} MB</span></div>
        <progress max={state.system.total} value={state.system.ram}></progress>
      </div>
    </div>
  </aside>
  <div class="shell">
    <header>
      <button class="mobile icon" aria-label={$t('Меню')} on:click={() => (drawer = true)}>
        <Menu />
      </button>
      <div class="crumb">
        <Layers size={17} />
        {$t('Рабочая область')}
        <ChevronRight size={14} /> <strong>{menu[page]}</strong>
      </div>
      <div class="spacer"></div>
      <span class="time"><Clock3 size={15} />{$format.clock(now)} MSK</span>
      <span class="tag" class:amber={demo} class:red={state.live || realNodes.length > 0}>
        {demo ? 'DEMO' : realNodes.length ? 'LIVE' : state.live ? 'LIVE ENABLED' : 'LIVE OFF'}
      </span>
      <button class="icon" title={$language === 'ru' ? 'English' : 'Русский'} on:click={toggleLanguage}>
        <Globe size={17} />
      </button>
      {#if !demo}<button class="icon" title={$t('Выход')} on:click={signOut}>
          <LogOut size={17} />
        </button>{/if}
      <button class="avatar" on:click={() => go(10)}>ND</button>
    </header>
    <main>
      <div class="title">
        <h1>{menu[page]}</h1>
        {#if page === 0 || page === 1}
          <button class="selector" on:click={() => go(9)}>
            <span class="bank">
              {!demo && conn && conn.adapter !== 'tbank'
                ? providers[conn.adapter]?.name?.[0] || '•'
                : $t('Т')}
            </span>{demo ? $t('Т-Банк · Демо') : conn?.name || $t('Подключить')}<ChevronDown size={14} />
          </button>
        {/if}
        <div class="spacer"></div>
        {#if page === 4}<button on:click={() => showArchive(scope)}>{$t('Архив заявок')}</button>{/if}
        {#if [0, 2, 5, 6, 9].includes(page)}<button
            class="primary"
            on:click={() =>
              page === 2
                ? edit(null)
                : page === 9
                  ? (changeAdapter('tbank'), open('key'))
                  : run(undefined, page === 6 ? 'Data' : 'Backtest')}
          >
            <Plus size={18} />{page === 2
              ? $t('Стратегия')
              : page === 9
                ? $t('Подключить')
                : page === 6
                  ? $t('Загрузить')
                  : $t('Новый запуск')}
          </button>{/if}
      </div>
      {#if !online && !modal}<ConnectionWarning
          fresh={health.snapshot}
          {elapsed}
          busy={syncing}
          refresh={sync}
        />{/if}
      {#if online && page !== 10 && state.system.alerts && (!state.system.alerts.online || state.system.alerts.pending)}
        <div class="warning incident" role="alert">
          <strong>
            {$t(
              state.system.alerts.online
                ? 'Не удалось доставить оповещение'
                : 'Служба оповещений недоступна',
            )}
          </strong>
          <button on:click={() => go(10)}>{$t('Система')}</button>
        </div>
      {/if}
      {#if state.system.storage?.warning}
        <div class="warning incident disk-warning" role="alert">
          <strong>
            {$t('Хранилище')} · {state.system.storage.free == null
              ? '—'
              : $format.num(state.system.storage.free / 2 ** 20, 1) + ' MiB'}
          </strong>
          {#if state.system.storage.blocked}
            {$t(
              'Новые запуски заблокированы. API отзывает разрешение Live. Проверьте узлы и открытые заявки у брокера.',
            )}
          {:else}
            {$t(
              'Проверьте свободное место. При заполнении диска команды и события могут не записаться.',
            )}
          {/if}
          {#if page !== 10}<button on:click={() => go(10)}>{$t('Система')}</button>{/if}
        </div>
      {/if}
      {#if live.length}<div class="notice">
          <Radio size={16} />
          {$t('Активные узлы')} · {live.length}
          <button class="danger" on:click={() => open('emergency')}>{$t('Аварийное управление')}</button>
        </div>{/if}
      {#each realNodes as node}
        {#if !state.live || (node.phase !== 'starting' && !node.supervised) || node.review}
          <div class="warning incident">
            <strong>Live · {node.strategy.symbol} · {node.account}</strong>
            {#if !node.supervised}
              {$t(
                'Контроль связи с API не подтверждён. Робот может продолжать торговлю. Проверьте узел.',
              )}
            {:else if !node.api_online || !state.live}
              {$t(
                'Нет разрешения API на торговлю. Проверьте статус узла. Ранее выставленные заявки могут исполниться.',
              )}
            {:else}
              {$t('Связь с API восстановлена. Узел на паузе до сверки остатков RUB, заявок и позиций.')}
            {/if}
            <button on:click={() => detail(node)}>{$t('Проверить узел')}</button><button
              on:click={() => inspectAccount(node)}
            >
              {$t('Сверить с брокером')}
            </button>
          </div>
        {/if}
      {/each}
      {#each problems.filter((r: any) => !(realNodes.some((n: any) => n.id === r.id) && (!state.live || !r.supervised || r.review) && !r.expired && r.phase !== 'stale')) as issue}
        <div class="warning incident">
          <strong>{issue.mode} · {issue.strategy.symbol} · {issue.account}</strong>
          {#if stoppedExposure(issue)}
            <span>
              {$t('Узел остановлен. Последние данные робота')} · {$t('Позиция')}
              {issue.units ?? '—'}
              {$t('шт.')} · {$t('Активные заявки')}
              {issue.orders?.length ?? '—'}
            </span>
          {:else}
            {issue.expired
              ? $t('Дневной профиль истёк. Проверьте заявки у брокера.')
              : issue.recovery &&
                  startupLabels[issue.startup] &&
                  !['matched', 'reviewed'].includes(issue.startup)
                ? $t(startupLabels[issue.startup])
                : issue.recovery
                  ? $t('Восстановление на паузе. Сверьте деньги, позиции и заявки до возобновления.')
                  : $t('Статус торгового узла требует проверки. Сверьте активные заявки у брокера.')}
          {/if}
          <button on:click={() => detail(issue)}>{$t('Проверить узел')}</button><button
            on:click={() => inspectAccount(issue)}
          >
            {$t('Сверить с брокером')}
          </button>
        </div>
      {/each}
      {#each uncertain as id (id)}
        <div class="warning incident uncertain">
          <span>{$t('Ответ API потерян. Проверьте команду перед повтором.')} · {id}</span>
          <button on:click={() => inspectCommands(id)}>{$t('Команды узлов')}</button>
          <button aria-label={$t('Закрыть')} on:click={() => dismissCommand(id)}><X size={15} /></button>
        </div>
      {/each}
      {#each live.filter((r: any) => r.archive_error) as r}
        <p class="warning">
          {r.strategy.symbol} · {$t(
            'Архив заявок может быть неполным. Проверьте свободное место и доступ к базе.',
          )}
        </p>
      {/each}
      {#each live.filter((r: any) => r.journal_error) as r}
        <p class="warning">
          {r.strategy.symbol} · {$t('Журнал команд неполный. Проверьте состояние заявок.')}
        </p>
      {/each}
      {#if page !== 8}
        {#each live.filter((r: any) => r.receipt && now - r.receipt.at < 20) as r}
          <div class="row wrap" class:warning={r.receipt.state !== 'processed'}>
            <span>
              {robotLabel(r)} · {executionLabel(r, $t)} · {actions[r.receipt.op]} · {r.receipt.state ===
              'processed'
                ? $t('Команда обработана узлом. Проверьте итог в заявках.')
                : r.receipt.state === 'unknown'
                  ? $t('Результат неизвестен')
                  : $t('Отказ узла ·') + ' ' + $commandReason(r.receipt.reason)}
            </span>
            <button on:click={() => inspectCommands(r.receipt.id)}>{$t('Команды узлов')}</button>
          </div>
        {/each}
      {/if}
      {#if !demo && [0, 1, 4].includes(page)}
        <Workspace
          keys={state.keys}
          {providers}
          {connection}
          {account}
          {scope}
          {live}
          {shown}
          portfolioOnly={page === 1}
          select={switchAccount}
          filter={filterNodes}
        />
      {/if}
      {#if page === 0 || page === 4}
        {#if training}
          <section class="training">
            <strong>{$t('Тренажёр')} · {training.strategy.symbol} · {phases[training.phase]}</strong>
            <span>{$t('Синтетические котировки')} · {training.engine}</span>
            <Feed run={training} />
            <span>
              {$t('Доступно')}
              {training.cash ? $format.num(training.cash) : '—'} ₽ · {training.units || 0}
              {$t('шт.')}
            </span>
            {#if !training.manual}<span>{training.strategy.name}</span><Evaluation
                run={training}
              /><button type="button" on:click={() => detail(training, 'history')}>
                {$t('Решения')}
              </button>{/if}
            {#if ['running', 'paused'].includes(training.phase)}
              <button
                on:click={() => action(training.phase === 'paused' ? 'resume' : 'pause', training)}
              >
                {training.phase === 'paused' ? actions.resume : actions.pause}
              </button>
              <button on:click={() => action('stop', training)}>{actions.stop}</button>
            {/if}
          </section>
        {:else if demo || (page === 4 && scope === 'all')}
          <div class="training">
            <button on:click={() => run(undefined, 'Training')}>
              <Play size={15} />{$t('Запустить тренажёр')}
            </button><span>{$t('Синтетические котировки')} · {$t('Без ключей и реальных денег')}</span>
          </div>
        {/if}
      {/if}
      {#if page === 0 || page === 4}
        {#each connected as node (node.id)}
          <section class="panel feed-strip">
            <button on:click={() => detail(node)}>
              {robotLabel(node)} · {executionLabel(node, $t)}
              <ChevronRight size={14} />
            </button>
            <span>{phases[node.phase]}</span>
            <Feed run={node} /><Evaluation run={node} />
          </section>
        {/each}
      {/if}
      {#if page === 4 && compareVisible && account && !demo}<AccountStatus
          {account}
          snapshot={portfolio}
          busy={balanceBusy}
          failure={balanceFailure}
          stale={balanceStale}
        />{/if}
      {#if page === 4 && compareVisible && portfolio?.comparison}
        <Reconcile
          snapshot={portfolio}
          {account}
          {now}
          {online}
          node={state.broker_heads.includes(portfolio.comparison.run)
            ? runs.find((r: any) => r.id === portfolio.comparison.run)
            : null}
          refresh={balance}
        />
      {:else if page === 4 && compareVisible && account && !portfolio}
        <button disabled={balanceBusy} on:click={balance}>{$t('Обновить заявки')} · {account}</button>
      {/if}
      {#if (page === 0 || page === 4) && (demo || live.length)}
        {#key scope}
          {#if training}<Orders runs={[training]} {online} {action} />{/if}
          {#if connected.length || (demo && !training)}<Orders
              {api}
              runs={connected}
              liveEnabled={state.live}
              {demo}
              {online}
              {action}
            />{/if}
        {/key}
      {/if}
      {#if page === 0 || page === 1}
        <div class="grid">
          <section class="panel equity">
            <div class="row">
              <h3>{$t('Стоимость портфеля')}</h3>
              <div class="spacer"></div>
              {#if demo}<div class="interval">
                  {#each formats as f, i}<button class:chosen={span === i} on:click={() => (span = i)}>
                      {$t(f)}
                    </button>{/each}
                </div>{:else}<button
                  class="icon"
                  aria-label={$t('Обновить')}
                  disabled={!account || balanceBusy}
                  on:click={balance}
                >
                  <RefreshCw size={16} />
                </button>{/if}
            </div>
            {#if !demo && account}<AccountStatus
                {account}
                snapshot={portfolio}
                busy={balanceBusy}
                failure={balanceFailure}
                stale={balanceStale}
              />{/if}
            {#if capital !== null}
              <div class="capital">{$format.num(capital)} <span>₽</span></div>
              {#if demo || portfolioNumber(portfolio.dailyYield) !== null}<div
                  class="change"
                  class:red={delta < 0}
                >
                  {#if delta >= 0}<ArrowUpRight size={17} />{:else}<ArrowDownRight
                      size={17}
                    />{/if}{delta >= 0 ? '+' : ''}{$format.num(delta)} ₽
                  {#if capital !== delta}<b>
                      {$format.num((100 * delta) / (capital - delta))}%
                    </b>{/if}<span>
                    {demo ? $t('за период') : $t('сегодня')}
                  </span>
                </div>
              {/if}{#if demo}<Chart rows={chart} />{:else}
                {#if portfolio.curve?.length > 1}<Chart
                    rows={portfolio.curve.map((v: any) => ({ time: v[0], value: +v[1] }))}
                    height={180}
                  />{/if}
                {#if portfolio.cash}{#each ['money', 'blocked'] as k}<div class="pair">
                      {k === 'money' ? $t('Деньги') : $t('Заблокировано')}<span>
                        {cashRows(portfolio.cash[k], $format.num)}
                      </span>
                    </div>{/each}{:else if portfolio.cash === null}<p class="warning">
                    {$t('Остатки и блокировки недоступны')}
                  </p>{/if}
                <div class="stats">
                  {#each ['totalAmountShares', 'totalAmountBonds', 'totalAmountCurrencies', 'totalAmountEtf'] as field, i}<article>
                      {[$t('Акции'), $t('Облигации'), $t('Валюты'), $t('Фонды')][i]}
                      <h2>
                        {portfolioNumber(portfolio[field]) !== null
                          ? $format.num(portfolioNumber(portfolio[field])) + ' ₽'
                          : '—'}
                      </h2>
                    </article>{/each}
                </div>{/if}
            {:else if !account}<div class="empty">
                <ChartNoAxesCombined size={38} />
                <h2>{$t('Подключите брокерский счёт')}</h2>
                <p>{$t('Баланс, позиции и результат за день появятся здесь.')}</p>
                <button on:click={() => go(9)}>{$t('Подключения')} <ChevronRight size={16} /></button>
              </div>{/if}
          </section>
          <section class="panel pulse">
            <div class="row">
              <Activity class="teal" size={20} />
              <h2>{$t('Пульс робота')}</h2>
              <div class="spacer"></div>
              <i class:off={!demo && !shown.length}></i>
            </div>
            {#if current || demo}
              <button class="wide" on:click={() => (current ? detail(current) : go(2))}>
                <Bot size={18} />{activeStrategy.name}<span>{activeStrategy.symbol}</span><ChevronRight
                  size={15}
                />
              </button>
              <Evaluation run={current} />
              <div class="steps">
                {#each paths as name, i}
                  <button
                    class:muted={!pulse[i]}
                    on:click={() => {
                      if (current) detail(current)
                      else {
                        step = i
                        open('guide')
                      }
                    }}
                  >
                    <em>
                      {#if pulse[i]}<Check size={12} />{:else}{i + 1}{/if}
                    </em>{name}<span>{pulse[i] || '—'}</span>
                  </button>
                {/each}
              </div>
              <div class="bottom">
                <Clock3 size={14} />
                {demo && !current ? $t('Демонстрация') : phases[current?.phase]}
                <button class="text" on:click={() => (current ? detail(current) : go(8))}>
                  {$t('События')}
                  <ArrowUpRight size={14} />
                </button>
              </div>
            {:else}<div class="empty">
                <Bot size={36} />
                <p>{$t('Запустите первую стратегию')}</p>
                <button on:click={() => run()}>{$t('Бэктест')}</button>
              </div>{/if}
          </section>
          <section class="panel positions">
            <div class="row">
              <h2>{$t('Открытые позиции')}</h2>
              <b class="count">{knownPositions ? positions.length : '—'}</b>
              <div class="spacer"></div>
              <button
                class="text"
                disabled={page === 1 && !demo && (!portfolio || balanceStale)}
                on:click={() => (page === 0 ? go(1) : download(portfolio || positions, 'portfolio'))}
              >
                {page === 0 ? $t('Все позиции') : 'JSON'}
                <ChevronRight size={15} />
              </button>
            </div>
            {#if !demo && account}<AccountStatus
                {account}
                snapshot={portfolio}
                busy={balanceBusy}
                failure={balanceFailure}
                stale={balanceStale}
              />{/if}
            <div class="scroll">
              <table>
                <thead>
                  <tr>
                    {#each [$t('Актив'), $t('Кол-во'), $t('Ср. цена'), $t('Цена'), 'P&L'] as c}<th>
                        {c}
                      </th>{/each}
                  </tr>
                </thead>
                <tbody>
                  {#each positions as p}
                    {@const gain = positionResult(p)}
                    <tr>
                      <td>
                        <div class="row">
                          <b class="symbol" style:background={p[5]}>{p[0][0]}</b>
                          <div>{p[0]}<small>{demo ? $t(p[1]) : p[1]}</small></div>
                        </div>
                      </td><td>{p[2] ?? '—'}</td><td>{p[3] == null ? '—' : $format.num(p[3])}</td><td>
                        {p[4] == null ? '—' : $format.num(p[4])}
                      </td><td
                        class:teal={gain !== null && gain > 0}
                        class:red={gain !== null && gain < 0}
                      >
                        {#if gain !== null}{gain > 0 ? '+' : ''}{$format.num(gain)}
                          {p[6] || '₽'}{:else}—{/if}
                      </td>
                    </tr>
                  {/each}
                </tbody>
              </table>
            </div>
            {#if knownPositions && !positions.length}<p>
                {$t('Нет открытых позиций кроме валюты')}
              </p>{:else if !knownPositions && !balanceBusy && !balanceFailure}<p>
                {$t('Нет данных о позициях')}
              </p>{/if}
          </section>
          <section class="panel bots">
            <div class="row">
              <h2>{menu[2]}</h2>
              <div class="spacer"></div>
              <button class="text" on:click={() => go(2)}>
                {$t('Все')}
                <ChevronRight size={15} />
              </button>
            </div>
            {#each overviewBots as { node, strategy: s }, i}
              <button class="botrow" on:click={() => (node ? detail(node) : run(s))}>
                <em><Bot size={20} /></em>
                <div>
                  {s.name}<small>
                    {s.symbol} · v{s.version}{#if node}
                      · {executionLabel(node, $t)} · {node.id.slice(0, 8)}{/if}
                  </small>
                </div>
                {#if demo && !node}<svg viewBox="0 0 74 34" width="72" height="34">
                    <polyline
                      fill="none"
                      stroke={i === 1 ? '#ff7b89' : '#00cfbe'}
                      stroke-width="1.6"
                      points={wave(338 + i * 2, 36)
                        .map((v, j) => j * 2 + ',' + (23 - v * 2))
                        .join(' ')}
                    />
                  </svg>{/if}
                <span class="tag">{node ? phases[node.phase] : demo ? 'DEMO' : 'v' + s.version}</span>
              </button>
              {#if node}<RobotOrders {node} {online} inspect={inspectOrder} />{/if}
            {/each}
            <button class="wide center" on:click={() => edit(null)}>
              <Plus size={16} />{$t('Создать стратегию')}
            </button>
          </section>
        </div>
      {:else if page === 2}
        <div class="cards">
          {#each state.strategies as s}
            <section class="panel">
              <div class="row">
                <Bot size={23} class="teal" />
                <h2>{s.name}</h2>
                <button class="version-link" title={$t('История версий')} on:click={() => historyFor(s)}>
                  <History size={15} />v{s.version}
                </button>
              </div>
              <p>{s.symbol} · 1H</p>
              {#if s.restored_from}<small>{$t('На основе')} v{s.restored_from}</small>{/if}
              {#if s.tested}
                <p class="teal">
                  {$t('Бэктест')} · {s.tested.run.slice(0, 8)} · {s.tested.venue} · {s.tested.engine ===
                  'russian'
                    ? 'T-Bank'
                    : 'NautilusTrader'}<br />{$format.period(s.tested.window)}{#if s.tested.synthetic}<br
                    />{$t('Синтетические котировки')}{/if}
                </p>
              {/if}
              <p>{s.plugin || (s.entry ? rules[s.entry] : signals[s.signal])} · {s.fast} / {s.slow}</p>
              {#each live.filter((r: any) => r.strategy.id === s.id) as node (node.id)}
                <RobotOrders {node} {online} inspect={inspectOrder} />
              {/each}
              <button class="wide center strategy-archive" on:click={() => showArchive('all', s)}>
                <History size={16} />{$t('Заявки стратегии')}
              </button>
              <div class="row">
                <button title={$t('Настройки')} on:click={() => edit(s)}>
                  <SlidersHorizontal size={17} />
                </button><button title={$t('Клонировать')} on:click={() => edit(s, true)}>
                  <Copy size={17} />
                </button><button class="primary" on:click={() => run(s)}>
                  <Play size={15} />{$t('Запуск')}
                </button>
              </div>
            </section>
          {/each}
        </div>
      {:else if page === 3}
        <section class="panel market">
          {#if marketChoices.length}
            <label>
              {$t('Источник котировок')}
              <select
                value={JSON.stringify([connection, account])}
                on:change={(e) => chooseMarket(e.currentTarget.value)}
              >
                {#if !capabilities.includes('Market')}<option
                    disabled
                    value={JSON.stringify([connection, account])}
                  >
                    {$t('Выберите источник')}
                  </option>{/if}
                {#each marketChoices as choice}<option value={choice.value}>
                    {choice.key.name} · {choice.key.env}{choice.account ? ' · ' + choice.account : ''}
                  </option>{/each}
              </select>
            </label>
          {/if}
          <div class="row wrap">
            {#each favorites as fav}<button
                class:chosen={ticker === fav}
                on:click={() => {
                  ticker = fav
                  if (connection) quote()
                }}
              >
                {fav}
              </button>{/each}
            <button
              on:click={() => {
                ticker = ticker.toUpperCase()
                if (/^[A-Z0-9]+$/.test(ticker)) {
                  favorites = favorites.includes(ticker)
                    ? favorites.filter((v) => v !== ticker)
                    : [...favorites, ticker]
                  try {
                    localStorage.watchlist = JSON.stringify(favorites)
                  } catch {
                    /* Keep the list in memory. */
                  }
                }
              }}
            >
              {favorites.includes(ticker) ? $t('Убрать') : $t('В избранное')}
            </button>
          </div>
          <form class="row" on:submit|preventDefault={quote}>
            <input
              placeholder={$t('Тикер')}
              bind:value={ticker}
              maxlength="12"
              on:input={clearQuote}
            /><button disabled={!capabilities.includes('Market') || marketBusy || !ticker.trim()}>
              {$t('Котировки')}
            </button>
          </form>
          {#if capabilities.includes('Market')}
            <label class="auto-market">
              <input type="checkbox" bind:checked={autoMarket} disabled={!ticker.trim()} />{$t(
                'Обновлять каждые 15 с',
              )}
            </label>
          {/if}
          {#if marketBusy}<p role="status">{$t('Обновляем котировки…')}</p>{/if}
          {#if marketFailure}<p role="alert" class="warning">{$message(marketFailure)}</p>{/if}
          {#if market}
            <h2>{market.symbol} · {market.venue} · 1H</h2>
            <p class:warning={marketStale}>
              {$t(market.provider)} · {$t('Запрос выполнен')} · {$format.date(market.observed)}
              {$format.clock(market.observed)} MSK
              {#if market.book}
                <br />
                {#if market.book.event}
                  {$t('Время стакана')} · {$format.date(market.book.event)}
                  {$format.clock(market.book.event)} MSK
                {:else}
                  {$t('Источник не указал время стакана')}
                {/if}
              {/if}
              · {Math.floor(marketAge / 1000)}
              {$t('сек.')}
              {#if marketStale}
                · {$t('Снимок устарел')}{/if}
            </p>
            <div class="market-grid" class:with-book={!!market.book}>
              {#if market.book && depth}<Depth
                  book={market.book}
                  view={depth}
                  {account}
                  mode={marketMode}
                  stale={marketStale}
                  inspect={inspectOrder}
                />{/if}
              <div class="market-chart">
                {#if market.candles.length}
                  <Chart
                    candles={true}
                    height={340}
                    precision={market.precision}
                    {lines}
                    keepRange={true}
                    rows={market.candles.map((c: any) => ({
                      time: Date.parse(c.time) / 1000,
                      open: money(c.open),
                      high: money(c.high),
                      low: money(c.low),
                      close: money(c.close),
                    }))}
                  />
                  <small>{$t('Ось времени')} · UTC</small>
                {:else}<p>{$t('Нет свечей за выбранный период')}</p>{/if}
                {#if !market.book}<p>
                    {$t('Исторические свечи, без стакана. Возможна задержка данных.')}
                  </p>{/if}
              </div>
            </div>
          {:else if !capabilities.includes('Market')}<p>
              {$t('Выберите источник котировок в подключениях.')}
            </p>
            <button on:click={() => go(9)}>{$t('Подключения')}</button>{/if}
        </section>
      {:else if page === 4}
        <section class="panel">
          {#if compareVisible && portfolio && !portfolio.comparison}
            <div class="row">
              <h2>{$t('У брокера ·')} {account}</h2>
              <button class="icon" aria-label={$t('Обновить заявки')} on:click={balance}>
                <RefreshCw size={17} />
              </button>
            </div>
            <p>
              {$t('Проверено')}
              {$format.clock(portfolio.observed)}
              {$t('МСК. Фактическое состояние уточняйте у брокера.')}
            </p>
            {#if portfolio.brokerOrders}
              {#each portfolio.brokerOrders as o}<div class="pair">
                  <span>{o.figi || o.instrumentUid} · {o.direction}</span>
                  {o.lotsExecuted}/{o.lotsRequested}
                  {$t('лотов ·')}
                  {o.executionReportStatus}
                </div>
              {:else}<p>{$t('Активных заявок нет')}</p>{/each}
            {:else}<p>{$t('Список заявок недоступен')}</p>{/if}
          {/if}
          <h2>{$t('Лимитные заявки DAY')}</h2>
          <p>{$t('Выберите работающий узел. Цена в рублях, количество в бумагах с учётом лота.')}</p>
          {#each shown as r (r.id)}
            <div class="entry node-entry">
              <div>
                {robotLabel(r)}<small>
                  {executionLabel(r, $t)} · {r.manual ? $t('Ручной') : $t('Авто')} · {phases[r.phase]} · {r.id.slice(
                    0,
                    8,
                  )}
                </small>
              </div>
              <button disabled={!canPrice(r, 'buy', state.live)} on:click={() => action('buy', r)}>
                {$t('Купить')}
              </button><button
                disabled={!canPrice(r, 'sell', state.live)}
                on:click={() => action('sell', r)}
              >
                {$t('Продать')}
              </button>
            </div>
            {#each r.orders || [] as o}<div class="entry">
                {o.side}
                {o.qty} × {o.price} · {o.status}<button
                  disabled={!canPrice(r, 'replace', state.live)}
                  on:click={() => action('replace', r, o.id)}
                >
                  {$t('Изменить')}
                </button><button on:click={() => action('cancel', r, o.id)}>{$t('Отменить')}</button>
              </div>{/each}
          {:else}{#if scope !== 'all'}<p>
                {$t('Для этого выбора нет работающих узлов.')}
              </p>{:else if !demo}<button on:click={() => run(undefined, 'Paper')}>
                {$t('Запустить Paper')}
              </button>{/if}{/each}
        </section>
      {:else if page === 5 || page === 6}
        {#if page === 5 && comparisons.length}
          {#key comparisons}<Compare {signals} reports={comparisons} remove={unpin} {download} />{/key}
        {/if}
        <section class="panel">
          <div class="row">
            <svelte:component this={icons[page]} class="teal" size={22} />
            <h2>{page === 5 ? $t('История бэктестов') : $t('Каталоги Parquet')}</h2>
          </div>
          {#if page === 5}<p>
              {$t(
                'BacktestNode · Часовые свечи. Выберите запуск для просмотра кривой капитала, сделок и решений.',
              )}
            </p>
            {#each tests as r (r.id)}
              {@const pinned = comparisons.findIndex((item) => item.id === r.id)}
              <div class="test-row">
                <button class="entry" on:click={() => detail(r)}>
                  <div>
                    {r.strategy.name} · v{r.strategy.version} · {r.strategy.symbol}<small>
                      {r.engine === 'standard' ? 'NautilusTrader' : 'T-Bank'} · {r.venue || 'MOEX'} · {$format.period(
                        r.result?.window || [r.start, r.end],
                      )} · {r.data ? 'Parquet' : $t('Учебные свечи')} · {r.result?.fast ||
                        r.strategy.fast}/{r.result?.slow || r.strategy.slow}
                    </small>
                  </div>
                  {#if r.result}<span
                      class:teal={+(r.result.net_pnl ?? r.result.net_pnl_rub) >= 0}
                      class:red={+(r.result.net_pnl ?? r.result.net_pnl_rub) < 0}
                    >
                      {$format.num(r.result.net_pnl ?? r.result.net_pnl_rub)}
                      {r.result.currency || 'RUB'}
                    </span> <span>DD {$format.num(+r.result.max_drawdown * 100)}%</span>{:else}{phases[
                      r.phase
                    ]}{/if}<ChevronRight size={16} />
                </button>
                {#if r.phase === 'done' && r.result}
                  <button
                    class="pin-test"
                    class:chosen={pinned >= 0}
                    aria-pressed={pinned >= 0}
                    disabled={!!fetchingReport || (pinned < 0 && comparisons.length >= 3)}
                    on:click={() => pin(r.id)}
                  >
                    {fetchingReport === r.id ? '…' : pinned >= 0 ? '✓ ' + 'ABC'[pinned] : $t('Сравнить')}
                  </button>
                {/if}
              </div>
            {:else}<div class="empty">
                <FlaskConical size={36} />
                <p>{$t('Испытайте стратегию на учебных данных')}</p>
                <button on:click={() => run()}>{$t('Первый бэктест')}</button>
              </div>{/each}
          {:else}<p>
              {#if historyProvider}{historyProvider.name} · {$t(
                  'Часовые свечи по времени закрытия',
                )}{:else}{$t(
                  'Выберите MOEX ISS для загрузки без токена или Т-Банк для брокерского справочника TQBR. Для импорта разместите каталог на сервере по инструкции.',
                )}{/if}
            </p>
            {#each state.catalogs as c}<div class="entry">{c} {$t('· импорт')}</div>{/each}
            {#each visibleRuns.filter((x: any) => x.mode === 'Data') as r}<button
                class="entry"
                on:click={() => detail(r)}
              >
                {r.strategy.symbol} · {providers[r.source]?.name || r.source} · {$format.period([
                  r.start,
                  r.end,
                ])}
                <span>{r.result || phases[r.phase]}</span>
              </button>{/each}
          {/if}
        </section>
      {:else if page === 7}
        {#each realNodes as node}
          <section class="panel active-limits">
            <div class="row wrap">
              <span class="tag red">Live</span>
              <h2>{node.strategy.name} · {node.strategy.symbol}</h2>
              <span>{node.account} · {phases[node.phase]}</span>
            </div>
            {#if node.risk}
              <Limits
                {labels}
                values={node.risk}
                next={state.risk}
                heading={$t('При запуске')}
                target={$t('Следующий запуск')}
              />
              {#if differs(state.risk, node.risk)}<p class="warning">
                  {$t('У этого робота действуют прежние лимиты. Сохранение не меняет работающий узел.')}
                </p>{/if}
            {:else}<p>{$t('Лимиты запуска неизвестны')}</p>{/if}
          </section>
        {/each}
        <section class="panel">
          <h2>{$t('Лимиты реального счёта')}</h2>
          <p>
            {$t(
              'Применяются при следующем запуске. Дневной профиль истекает в полночь по Москве. Один исполнитель на счёт.',
            )}
          </p>
          <div class="fields">
            {#each Object.keys(labels) as field}<label>
                {labels[field]}<input type="number" min="1" bind:value={risk[field]} />
              </label>{/each}
          </div>
          {#if editConflict}
            <p class="warning">
              {$t('Лимиты изменились. Проверьте текущие значения и повторите подтверждение.')}
            </p>
            <button on:click={() => resetLimits(state.risk)}>
              {$t('Загрузить сохранённые лимиты')}
            </button>
          {:else if invalidLimits}
            <p class="warning">
              {$t(
                'Нужны целые положительные значения. Заявка не должна превышать позицию, покупка — общую экспозицию.',
              )}
            </p>
          {/if}
          <button class="primary" disabled={editConflict || invalidLimits} on:click={() => open('risk')}>
            {$t('Сохранить лимиты')}
          </button>
        </section>
        {#if !demo}<Observation {phases} {api} {download} {labels} strategies={state.strategies} />{/if}
      {:else if page === 8}
        {#key commandFilter}<Commands {api} {download} {actions} initial={commandFilter} />{/key}
        <section class="panel">
          <div class="row">
            <input placeholder={$t('Поиск по журналу')} bind:value={query} /><button
              on:click={() => download(state.audit, 'audit')}
            >
              <Download size={16} />JSON
            </button>
          </div>
          {#each state.audit.filter((a: any) => a
              .join(' ')
              .toLowerCase()
              .includes(query.toLowerCase())) as a}
            <div class="entry">
              <span>#{a[0]} · {$format.date(a[1])} {$format.clock(a[1])}</span><b title={a[2]}>
                {a[2].startsWith('startup_') ? $t(startupLabels[a[2].slice(8)] || a[2]) : a[2]}
              </b><span>
                {a[3]}
              </span>
            </div>
          {:else}<p>{$t('Событий нет')}</p>{/each}
        </section>
      {:else if page === 9}
        {#if demo}<p class="warning">
            {$t(
              'Демонстрационная среда. Ввод ключей отключён. Перейдите в защищённый режим по инструкции установки.',
            )}
          </p>{/if}
        <section class="panel">
          <h2>{$t('Адаптеры')}</h2>
          <p>
            {$t(
              'Токен хранится на сервере в зашифрованном виде. Для просмотра используйте доступ только на чтение.',
            )}
          </p>
          {#each state.keys as k}<div class="entry">
              <div>
                {k.name} · {k.env}<small>
                  {providers[k.adapter]?.name || $t('Адаптер не установлен')} · {k.accounts.length}
                  {$t('счетов')}
                </small>
              </div>
              <button disabled={!providers[k.adapter]} on:click={() => selectKey(k.id)}>
                {connection === k.id ? $t('Выбран') : $t('Выбрать')}
              </button><button
                disabled={!providers[k.adapter]}
                on:click={() => {
                  key = { adapter: k.adapter, name: k.name, env: k.env, connection: k.id }
                  open('key')
                }}
              >
                {$t('Заменить')}
              </button><button
                class="danger"
                on:click={() => {
                  key = { connection: k.id }
                  operation = 'delete'
                  open('command')
                }}
              >
                {$t('Удалить')}
              </button>
            </div>{/each}
          {#if conn}
            <p>{providers[conn.adapter]?.name} · {capabilities.join(' · ')}</p>
            {#if capabilities.includes('Market')}<button on:click={() => go(3)}>
                {$t('Рынок')}
              </button>{/if}
            {#if providers[conn.adapter]?.local_feed}
              {#each ['Paper', 'Shadow'] as mode}
                {#if capabilities.includes(mode)}<button on:click={() => run(undefined, mode)}>
                    {mode === 'Paper' ? $t('Запустить Paper') : $t('Запустить Shadow')}
                  </button>{/if}
              {/each}
            {/if}
            {#if capabilities.includes('Data')}<button on:click={() => go(6)}>
                {$t('Данные')}
              </button>{/if}
          {/if}
          {#if account && conn}<label>
              {$t('Счёт')}<select
                value={account}
                on:change={(e) => switchAccount(connection, e.currentTarget.value)}
              >
                {#each conn.accounts as a}<option value={a.id}>
                    {a.name} · {a.id} · {a.access}
                  </option>{/each}
              </select>
            </label><button on:click={() => go(1)}>{$t('Портфель')}</button>{/if}
        </section>
        {#if !demo && conn?.adapter === 'tbank' && conn.env === 'sandbox'}
          {#key JSON.stringify([connection, conn.revision, account])}
            <Sandbox
              {api}
              {conn}
              {account}
              {online}
              {sync}
              {balance}
              select={switchAccount}
              occupied={live.some((r: any) => r.mode === 'Sandbox' && r.account === account)}
            />
          {/key}
        {/if}
        {#if !demo && account && conn?.adapter === 'tbank' && conn.accounts.some((a: any) => a.id === account && a.access === 'ACCOUNT_ACCESS_LEVEL_FULL_ACCESS')}
          {#key JSON.stringify([connection, conn.revision, account])}
            <Cache
              {api}
              {conn}
              {account}
              {online}
              occupied={live.some(
                (r: any) =>
                  r.account === account && r.mode === (conn.env === 'sandbox' ? 'Sandbox' : 'Live'),
              )}
            />
          {/key}
        {/if}
      {:else}
        <div class="cards">
          {#each [['NautilusTrader', state.system.engine ? $t('Python · найден') : $t('Нет сборки')], ['RAM', state.system.ram + ' / ' + state.system.total + ' MB'], ['CPU · load 1m', state.system.load + ' / ' + state.system.cores], [$t('Свободный диск'), state.system.disk == null ? '—' : $format.num(state.system.disk, 1) + ' GiB'], [$t('Температура'), state.system.temp ? state.system.temp + ' °C' : '—'], ['WebSocket', health.stream ? 'Online' : 'Offline']] as p}<div
              class="panel"
            >
              <h3>{p[0]}</h3>
              <h2>{p[1]}</h2>
            </div>{/each}
        </div>
        <Alerts info={state.system.alerts} {online} {api} {sync} />
        {#if state.system.storage}<Storage {api} capacity={state.system.storage} />{/if}
        {#if state.system.russian_build}<Engine build={state.system.russian_build} />{/if}
        <section class="panel process-metrics">
          <h2>{$t('Процессы')}</h2>
          <p>
            {$t('Доступно с учётом лимитов')} · {state.system.headroom} MiB {#if state.system.reserve}· {$t(
                'Резерв',
              )}
              {state.system.reserve} MiB{/if}
          </p>
          <p>{$t('RSS показывает память процесса. Загрузка CPU указана в процентах одного ядра.')}</p>
          {#each state.processes as process}
            <div class="entry">
              <div>{process.name}<small>PID {process.pid}</small></div>
              <span>RSS {$format.num(process.rss, 1)} MiB</span>
              <span>CPU {process.cpu === null ? '—' : $format.num(process.cpu) + '%'}</span>
              {#if process.run}<button
                  on:click={() => detail(runs.find((r: any) => r.id === process.run))}
                >
                  {$t('Проверить узел')}
                </button>{/if}
            </div>
          {/each}
        </section>
        {#if !demo}<Owner {api} {lock} remaining={state.recovery_left} /><Backup {api} />{/if}
        <p>
          {$t('Nautilus Deck · независимый интерфейс.')}
          <a href="https://www.tradingview.com/" target="_blank" rel="noreferrer">
            Lightweight Charts™ by TradingView
          </a>
        </p>
      {/if}
      {#if [2, 4, 8].includes(page)}<section class="panel">
          <h2>{$t('История запусков')}</h2>
          {#each visibleRuns as r}<button class="entry" on:click={() => detail(r)}>
              <div>
                {r.strategy.name} · {r.strategy.symbol}<small>
                  {$format.date(r.at)} · {$format.clock(r.at)}
                </small>
              </div>
              <span class="tag" class:red={r.mode === 'Live'}>{r.mode}</span>{phases[
                r.phase
              ]}<ChevronRight size={16} />
            </button>{:else}<p>{$t('Пока нет запусков')}</p>{/each}
        </section>{/if}
      {#if [2, 4, 5, 6, 8].includes(page) && (pages.length > 1 || state.before)}
        <div class="row archive-pages">
          <button disabled={pages.length === 1} on:click={() => paginate(true)}>
            {$t('Новые запуски')}
          </button>
          <span>{$t('Страница')} {pages.length}</span>
          <button disabled={!state.before} on:click={() => paginate(false)}>
            {$t('Ранние запуски')}
          </button>
        </div>
      {/if}
    </main>
  </div>
  <div class="mobile dock">
    {#each [0, 1, 2, 5] as i}<button class:teal={page === i} on:click={() => go(i)}>
        <svelte:component this={icons[i]} size={20} />{menu[i]}
      </button>{/each}<button on:click={() => (drawer = true)}><Ellipsis size={20} />{$t('Ещё')}</button>
  </div>
  {#if modal}
    <div class="overlay" use:fitDialog={modal}>
      <button class="shade" aria-label={$t('Закрыть')} on:click={() => open('')}></button>
      <form
        class="dialog panel"
        class:expanded={['run', 'strategy', 'detail', 'promote', 'node-orders', 'versions'].includes(
          modal,
        )}
        class:large={modal === 'detail' || modal === 'archive' || recovering}
        class:orderwide={modal === 'node-orders' ||
          modal === 'archive' ||
          (modal === 'detail' && tab === 'orders')}
        on:submit|preventDefault={submit}
      >
        <button class="x icon" type="button" aria-label={$t('Закрыть окно')} on:click={() => open('')}>
          <X size={20} />
        </button>
        {#if !online}<ConnectionWarning
            fresh={health.snapshot}
            {elapsed}
            busy={syncing}
            refresh={sync}
          />{/if}
        {#if modal === 'node-orders'}
          <h2>{$t('Заявки узла')} · {inspectedRun.slice(0, 8)}</h2>
          {#if inspected}
            <p>{robotLabel(inspected)} · {executionLabel(inspected, $t)} · {phases[inspected.phase]}</p>
            <Orders
              {api}
              runs={[inspected]}
              initialKey={inspectedRun + ':' + inspectedOrder}
              liveEnabled={state.live}
              {online}
              {action}
            />
          {:else}
            <p class="warning">{$t('Узел больше не активен. Проверьте снимки заявок в архиве.')}</p>
          {/if}
          <button type="button" on:click={() => showArchive('run:' + inspectedRun)}>
            {$t('Архив заявок')}
          </button>
        {:else if modal === 'archive'}
          <OrderArchive {api} {download} scope={archiveScope} strategy={archiveStrategy} />
        {:else if modal === 'guide'}
          <small>NAUTILUS DECK · 0{step + 1} / 05</small>
          <h2>{$t(tips[step][0])}</h2>
          <p>{$t(tips[step][1])}</p>
          <progress max="5" value={step + 1}></progress>
          <div class="row">
            <button type="button" disabled={!step} on:click={() => step--}>{$t('Назад')}</button><button
              type="button"
              class="primary"
              on:click={() => (step < 4 ? step++ : go(0))}
            >
              {step < 4 ? $t('Далее') : $t('Готово')}
            </button>
          </div>
        {:else if modal === 'promote'}
          {@const a = candidate.strategy}
          <h2>{$t('Сохранить параметры теста')}</h2>
          <p>
            {a.name} · v{a.version} · {a.symbol} · {candidate.venue} · {candidate.engine === 'russian'
              ? 'T-Bank'
              : 'NautilusTrader'}
          </p>
          <div class="pair">{$t('Исходные периоды')}<span>{a.fast} / {a.slow}</span></div>
          <div class="pair">
            {$t('Периоды в отчёте')}<strong class="teal">
              {candidate.result.fast} / {candidate.result.slow}
            </strong>
          </div>
          <p>{a.plugin || (a.entry ? rules[a.entry] + ' → ' + rules[a.exit] : signals[a.signal])}</p>
          <div class="pair">{$t('Доля средств, %')}<span>{a.allocation ?? 80}</span></div>
          <div class="pair">{$t('Отступ цены, тиков')}<span>{a.ticks}</span></div>
          <p>
            {$format.period(candidate.result.window)} · {$t('Комиссия, доля сделки')}
            {$format.decimal(candidate.fee)}
          </p>
          {#if !candidate.data}<p class="warning">
              {$t('Синтетические цены · результаты не отражают торговлю на бирже')}
            </p>{/if}
          <label>{$t('Название')}<input required maxlength="40" bind:value={candidateName} /></label>
          <p>{$t('Создастся отдельная стратегия без привязки к счёту. Запуск выполняется отдельно.')}</p>
        {:else if modal === 'versions'}
          <StrategyHistory
            {original}
            {api}
            {signals}
            {rules}
            {busy}
            stale={staleHistory}
            copy={(s) => edit(s, true)}
            bind:restore
          />
        {:else if modal === 'strategy'}
          {#if draft.tested}<p>
              {$t(
                'После изменения или копирования параметров понадобится новый бэктест для отметки в карточке.',
              )}
            </p>{/if}
          <h2>{$t('Параметры стратегии')}</h2>
          <label>{$t('Название')}<input required maxlength="48" bind:value={draft.name} /></label>
          <div class="fields">
            <label>
              {$t('Тикер')}<input required pattern={'[A-Z0-9]{2,12}'} bind:value={draft.symbol} />
            </label>
            <label>
              {$t('Сигнал')}<select bind:value={draft.signal}>
                {#each Object.keys(signals) as s}<option value={s}>{signals[s]}</option>{/each}
              </select>
            </label>
            <label>
              {$t('Быстрый период')}<input
                type="number"
                min="1"
                max="79"
                required
                bind:value={draft.fast}
              />
            </label>
            <label>
              {$t('Медленный период')}<input
                type="number"
                min="2"
                max="80"
                required
                bind:value={draft.slow}
              />
            </label>
            <label>
              {$t('Вход')}<select bind:value={draft.entry}>
                {#each Object.keys(rules) as k}<option value={k}>{rules[k]}</option>{/each}
              </select>
            </label>
            <label>
              {$t('Выход')}<select bind:value={draft.exit}>
                {#each Object.keys(rules) as k}<option value={k}>{rules[k]}</option>{/each}
              </select>
            </label>
            <label>
              {$t('Доля средств, %')}<input
                type="number"
                min="1"
                max="90"
                required
                bind:value={draft.allocation}
              />
            </label>
            <label>
              {$t('Отступ цены, тиков')}<input
                type="number"
                min="0"
                max="100"
                required
                bind:value={draft.ticks}
              />
            </label>
            {#if state.plugins.length}<label>
                Python<select bind:value={draft.plugin}>
                  <option value="">{$t('Встроенный')}</option>{#each state.plugins as p}<option>
                      {p}
                    </option>{/each}
                </select>
              </label>{/if}
          </div>
          <p>
            {draft.entry
              ? rules[draft.entry] + ' → ' + rules[draft.exit] + '.'
              : draft.plugin
                ? $t('Вход и выход определяет Python-модуль.')
                : draft.signal === 'trend'
                  ? $t('Вход, когда быстрая EMA выше медленной. Выход при обратном условии.')
                  : draft.signal === 'breakout'
                    ? $t('Вход выше верхней границы канала, выход ниже быстрой EMA.')
                    : draft.signal === 'reversion'
                      ? $t('Вход при RSI ниже 30 и цене ниже EMA. Выход при RSI от 55.')
                      : $t('Покупка в начале окна.')}
            {$t('Торговое окно 10–18 МСК. В пятницу с 16 часов стратегия выходит из позиции.')}
          </p>
        {:else if modal === 'run'}
          <h2>{form.mode === 'Data' ? $t('Загрузка истории') : $t('Новый запуск')}</h2>
          <label>
            {$t('Стратегия и инструмент')}<select bind:value={form.strategy}>
              {#each launchChoices as s}<option value={s.id}>
                  {s.name} · {s.symbol} · v{s.version}
                </option>{/each}
            </select>
          </label>
          {#if staleVersion}
            <p class="red">{$t('Версия стратегии изменилась. Откройте настройки заново.')}</p>
          {:else if launchStrategy && form.mode !== 'Data'}
            {@const a = launchStrategy}
            <p>
              {a.plugin || (a.entry ? rules[a.entry] + ' → ' + rules[a.exit] : signals[a.signal])} · {a.fast}
              / {a.slow}<br />{$t('Доля средств, %')}
              {a.allocation ?? 80} · {$t('Отступ цены, тиков')}
              {a.ticks}
            </p>
            {#if a.tested}
              <p>
                {$t('Бэктест')} · {a.tested.run.slice(0, 8)} · {a.tested.engine === 'russian'
                  ? 'T-Bank'
                  : 'NautilusTrader'} · {a.tested.venue}<br />{$format.period(
                  a.tested.window,
                )}{#if a.tested.synthetic}<br />{$t('Синтетические котировки')}{/if}
              </p>
              {#if a.tested.venue !== (form.mode === 'Backtest' ? form.venue : 'MOEX') || a.tested.engine !== (['Training', 'Backtest'].includes(form.mode) ? form.engine : 'russian')}
                <p class="red">{$t('Движок или площадка отличаются от бэктеста.')}</p>
              {/if}
            {/if}
          {/if}
          {#if form.mode !== 'Data'}<label>
              {$t('Режим')}<select bind:value={form.mode}>
                {#each ['Backtest', 'Training', 'Paper', 'Shadow', 'Sandbox', 'Live'] as m}<option
                    value={m}
                    disabled={(demo && !['Training', 'Backtest'].includes(m)) ||
                      !supports(m, capabilities, conn, account) ||
                      (m === 'Live' && !state.live)}
                  >
                    {m === 'Training' ? $t('Тренажёр') : m}
                  </option>{/each}
              </select>
            </label>
          {:else if historyProvider}
            <p>{historyProvider.name} · {form.venue} · {form.venue === 'MOEX' ? 'RUB' : 'USD'}</p>
            <label>
              {$t('Движок')}<select bind:value={form.engine}>
                {#each state.system.engines as engine}
                  {#if engine === 'standard' || form.venue === 'MOEX'}<option value={engine}>
                      {engine === 'russian' ? 'MOEX T-Bank' : 'NautilusTrader'}
                    </option>{/if}
                {/each}
              </select>
            </label>
            {#if !state.system.engines.includes(form.engine)}<p class="red">
                {$t('Выбранная сборка NautilusTrader не установлена')}
              </p>{/if}
            <p>{$t('Включите 14 дней до начала теста для прогрева индикаторов.')}</p>
            {#if historyProvider.id.startsWith('csv_')}<code>
                {launchStrategy?.symbol}.{form.venue}.csv
              </code>{/if}
          {:else}<label>
              {$t('Источник')}<select bind:value={form.source}>
                <option>MOEX</option><option
                  disabled={conn?.adapter !== 'tbank' || conn?.env !== 'sandbox'}
                >
                  TBank
                </option>
              </select>
            </label>{/if}
          {#if form.mode === 'Backtest'}
            <div class="fields">
              <label>
                {$t('Движок')}<select
                  bind:value={form.engine}
                  on:change={() => {
                    form.venue = 'MOEX'
                  }}
                >
                  <option value="russian" disabled={!state.system.engines.includes('russian')}>
                    MOEX T-Bank
                  </option>
                  <option value="standard" disabled={!state.system.engines.includes('standard')}>
                    NautilusTrader
                  </option>
                </select>
              </label>
              <label>
                {$t('Площадка')}<select bind:value={form.venue}>
                  <option>MOEX</option>
                  {#if form.engine === 'standard'}<option>XNAS</option><option>XNYS</option>{/if}
                </select>
              </label>
            </div>
            <p>
              {$t('Начальный баланс 300 000')}
              {form.venue === 'MOEX' ? '₽' : 'USD'} · {form.venue === 'MOEX'
                ? $t('Москва')
                : $t('Нью-Йорк')}
            </p>
            <label>
              {$t('Данные')}<select bind:value={form.data}>
                <option value="">
                  {$t('Учебные · июль — сентябрь 2026')}
                </option>{#each state.catalogs as c}<option>
                    {c}
                  </option>{/each}{#each datasets as r}<option
                    value={r.id}
                    disabled={r.symbol !== launchStrategy?.symbol || r.venue !== form.venue}
                  >
                    {r.symbol} · {r.venue} · {r.id.slice(0, 8)}
                  </option>{/each}
              </select>
            </label>
            {#if pickedDataset}<small>
                {providers[pickedDataset.source]?.name || pickedDataset.source || pickedDataset.venue} · {$format.period(
                  [pickedDataset.start, pickedDataset.end],
                )}
              </small>{/if}
            {#if mismatch}<p class="red">{$t('Каталог не соответствует тикеру или площадке')}</p>{/if}
            <label class="row">
              <input type="checkbox" bind:checked={form.optimize} />{$t(
                'Сравнить периоды и проверить на отложенных данных',
              )}
            </label>
            {#if form.optimize}<p>
                {$t(
                  'Минимум три недели. На первой части сравним заданные периоды с 5/20 и 12/48. Лучший по чистому PnL вариант проверим на последней части.',
                )}
              </p>{/if}
            <label>{$t('Комиссия, доля сделки')}<input required bind:value={form.fee} /></label>
          {:else if form.mode === 'Training'}
            <p>
              {$t('Без ключей и реальных денег')} · MOEX · 300 000 ₽ · {$t(
                'Лот 10 бумаг, предел позиции 100. Автостоп через 30 минут.',
              )}
            </p>
            <label>
              {$t('Движок')}<select bind:value={form.engine}>
                {#each state.system.engines as engine}<option value={engine}>
                    {engine === 'russian' ? 'MOEX T-Bank' : 'NautilusTrader'}
                  </option>{/each}
              </select>
            </label>
          {:else}
            <p>
              {conn
                ? conn.name +
                  ' · ' +
                  conn.env +
                  ' · ' +
                  (['Paper', 'Shadow'].includes(form.mode) ? $t('Локальное исполнение') : account)
                : $t('Сначала выберите подключение в разделе «Подключения».')}
            </p>
          {/if}
          {#if ['Data', 'Backtest'].includes(form.mode)}<div class="fields">
              <label>{$t('С даты')}<input type="date" required bind:value={form.start} /></label><label>
                {$t('По дату')}<input type="date" required bind:value={form.end} />
              </label>
            </div>
          {:else if form.mode === 'Training'}
            <label class="row">
              <input type="checkbox" bind:checked={form.manual} />{$t(
                'Только ручные заявки без исполнения сигналов',
              )}
            </label>
          {:else}
            {#if form.mode !== 'Shadow'}
              <label class="row">
                <input type="checkbox" bind:checked={form.manual} />
                {$t('Только ручные заявки без исполнения сигналов')}
              </label>
            {/if}
            <label>
              {$t('Начало по МСК · пусто для запуска сейчас')}<input
                type="datetime-local"
                bind:value={form.begin}
              />
            </label>
            <label>
              {form.manual
                ? $t('Запретить покупки с 16 МСК')
                : $t('Начать выход из позиции в 16 МСК')}<input
                type="date"
                required
                bind:value={form.until}
              />
            </label>{/if}
          {#if ['Sandbox', 'Live'].includes(form.mode)}<p>
              {form.begin
                ? $t(
                    'Узел подключится сейчас. В назначенное время он сверит остатки RUB, позицию и заявки с брокером. Пауза отменит автоматический старт.',
                  )
                : $t(
                    'Перед началом торговли узел сверит остатки RUB, позицию и активные заявки с брокером. При расхождении он останется на паузе.',
                  )}
            </p>{/if}
          {#if localPaper}
            <p>
              {$t(
                'Котировки и часовые свечи поступают от локального источника. Заявки исполняет симулятор NautilusTrader.',
              )}
            </p>
            <div class="pair">{labels.order}<b>{$format.num(launchRisk.order, 0)}</b></div>
            <div class="pair">{labels.position}<b>{$format.num(launchRisk.position, 0)}</b></div>
            {#if !state.system.engines.includes('russian')}<p class="red">
                {$t('Требуется сборка MOEX T-Bank')}
              </p>{/if}
          {/if}
          {#if form.mode === 'Sandbox'}
            <div class="pair">{$t('Макс. заявка, шт.')}<b>{$format.num(launchRisk.order, 0)}</b></div>
          {/if}
          {#if form.mode === 'Live'}
            <Limits {labels} values={launchRisk} heading={$t('Лимиты запуска')} />
            <p class="warning">{$t('Реальные деньги. Подтвердите счёт')} {runTarget.account}.</p>
            <label>{$t('Номер счёта')}<input required bind:value={confirm} /></label>{/if}
        {:else if modal === 'key'}
          <h2>{$t('Подключение')}</h2>
          {#if demo}<p>
              {$t('Ключи отключены в демо. Запустите защищённый сервер с учётной записью владельца.')}
            </p>
          {:else}
            <label>
              {$t('Адаптер')}<select
                aria-label={$t('Адаптер')}
                value={key.adapter}
                disabled={!!key.connection}
                on:change={(event) => changeAdapter(event.currentTarget.value)}
              >
                {#each state.adapters as provider}<option value={provider.id}>
                    {provider.name}
                  </option>{/each}
              </select>
            </label>
            <p>{selectedProvider?.capabilities.join(' · ')}</p>
            <label>{$t('Название')}<input required maxlength="40" bind:value={key.name} /></label>
            <label>
              {$t('Среда')}<select bind:value={key.env}>
                {#each selectedProvider?.environments || [] as env}<option value={env}>
                    {env}
                  </option>{/each}
              </select>
            </label>
            {#if key.env !== 'public'}<label>
                {$t('API-токен')}<input
                  type="password"
                  autocomplete="off"
                  required
                  bind:value={key.token}
                />
              </label>
            {:else if selectedProvider?.local_feed}<p>
                {$t(
                  'Котировки и часовые свечи поступают от локального источника. Заявки исполняет симулятор NautilusTrader.',
                )}
              </p>
            {:else}<p>{$t('Открытые данные без токена. Торговые команды недоступны.')}</p>{/if}
          {/if}
        {:else if modal === 'risk'}<h2>{$t('Применить лимиты')}</h2>
          <Limits
            {labels}
            values={riskBase}
            next={risk}
            heading={$t('Сохранено')}
            target={$t('После изменения')}
          />
          <p>{$t('Лимиты применятся к новым запускам. Работающие роботы сохранят прежние значения.')}</p>
        {:else if modal === 'emergency'}<h2>{$t('Аварийное управление')}</h2>
          <p>
            {$t(
              'Пауза блокирует новые сигналы. Остановка не гарантирует отмену заявок или закрытие позиций.',
            )}
          </p>
          {#each live as r}<h3>{robotLabel(r)} · {executionLabel(r, $t)} · {r.id.slice(0, 8)}</h3>
            <div class="row wrap">
              {#each ['pause', 'cancel', 'close', 'stop'] as op}<button
                  type="button"
                  disabled={op === 'close' && !canPrice(r, op, state.live)}
                  on:click={() => action(op, r)}
                >
                  {actions[op]}
                </button>{/each}
            </div>{/each}
        {:else if modal === 'command'}
          <h2>{order && operation === 'cancel' ? $t('Отменить заявку') : actions[operation]}</h2>
          {#if operation !== 'delete' && current?.id !== focusId}
            <p class="warning">{$t('Узел сменился. Повторно выберите заявку.')}</p>
          {:else}
            {#if current?.mode === 'Live' && current.risk && ['buy', 'sell', 'close', 'replace', 'resume'].includes(operation)}
              <Limits {labels} values={current.risk} heading={$t('Лимиты запуска')} />
              {#if differs(state.risk, current.risk)}<p class="warning">
                  {$t('У этого робота действуют прежние лимиты. Сохранение не меняет работающий узел.')}
                </p>{/if}
            {/if}
            {#if recovering}
              <p>
                {$t(
                  'Перед возобновлением сверяем свободные и заблокированные рубли, позицию и активные заявки по инструменту.',
                )}
              </p>
              {#if checking}
                <p role="status">{$t('Запрашиваем данные брокера…')}</p>
              {:else if snapshotCheck}
                <Reconcile
                  snapshot={snapshotCheck}
                  account={current.account}
                  {now}
                  {online}
                  node={current}
                  refresh={() => checkRecovery(current)}
                />
                {#if readyToResume}
                  <label class="row">
                    <input type="checkbox" required />{$t('Деньги, заявки и позиции сверены')}
                  </label>
                {:else}
                  <p class="warning">
                    {$t('Сверка не подтверждена или устарела. Проверьте расхождения и обновите данные.')}
                  </p>
                {/if}
              {:else}
                <button type="button" on:click={() => checkRecovery(current)}>
                  {$t('Обновить заявки')}
                </button>
              {/if}
            {/if}
            {#if order && operation !== 'delete'}<p>{$t('Заявка')} {order}</p>{/if}
            {#if operation === 'abort'}
              <p>
                {current.mode} · {current.strategy.symbol} · {$t(
                  'Незавершённый результат не будет доступен для бэктеста.',
                )}
              </p>
            {:else if operation !== 'delete'}
              <p>
                {robotLabel(current)} · {executionLabel(current, $t)} · {current.id.slice(0, 8)}
                {$t('· Позиция')}
                {current.units}
                {$t('шт.')}
              </p>
              {#if ['buy', 'sell'].includes(operation)}<label>
                  {$t('Количество бумаг')}<input type="number" min="1" required bind:value={qty} />
                </label>{/if}
              {#if ['buy', 'sell', 'close', 'replace'].includes(operation)}
                <Feed run={current} />
                <label>
                  {$t('Лимитная цена, ₽')}<input required inputmode="decimal" bind:value={price} />
                </label>
                {#if tradeChanged}
                  <p class="warning">
                    {$t('Изменились позиция, деньги или заявки. Откройте форму заново.')}
                  </p>
                {:else if preview}
                  <section class="trade-preview">
                    {#if preview.lot}<div class="pair">
                        {$t('Бумаг в лоте')}<b>{preview.lot}</b>
                      </div>{/if}
                    {#if preview.gross}
                      <div class="pair">
                        {$t(operation === 'replace' ? 'Остаток по новой цене' : 'Сумма по лимиту')}<b>
                          {preview.amount} × {$format.price(preview.value)} ₽
                        </b>
                      </div>
                      <div class="pair">{$t('Без комиссии')}<b>{$format.price(preview.gross)} ₽</b></div>
                      {#if preview.after !== null}<div class="pair">
                          {$t('Позиция после исполнения')}<b>{preview.after} {$t('шт.')}</b>
                        </div>{/if}
                    {/if}
                    {#if preview.error}<p class="warning">{$t(preview.error)}</p>{/if}
                  </section>
                {/if}
              {:else}<p>
                  {current.mode === 'Training'
                    ? $t('Без ключей и реальных денег')
                    : $t('Проверьте итог у брокера. Позиции не закрываются автоматически.')}
                </p>{/if}
            {/if}
          {/if}
        {:else if modal === 'detail' && current}
          <h2>{current.strategy.name} · {current.strategy.symbol} · {current.venue || 'MOEX'}</h2>
          <p>
            {executionLabel(current, $t)} · v{current.strategy.version} · {phases[current.phase]} · {current.id.slice(
              0,
              8,
            )}
          </p>
          {#if current.mode === 'Live' && current.risk}
            <details>
              <summary>{$t('Лимиты запуска')}</summary>
              <Limits {labels} values={current.risk} heading={$t('При запуске')} />
            </details>
          {/if}
          {#if current.mode === 'Data' && current.phase === 'done'}
            {@const match = state.strategies.find(
              (s: any) => s.id === current.strategy.id && s.symbol === current.strategy.symbol,
            )}
            <p>{providers[current.source]?.name || current.source} · {$t('Свечей')} {current.result}</p>
            {#if current.first_bar}<p>
                {$format.date(current.first_bar)}
                {$format.clock(current.first_bar)} — {$format.date(current.last_bar)}
                {$format.clock(current.last_bar)} MSK<br />{$t('Лот')}
                {current.lot_size} · {$t('Шаг цены')}
                {$format.decimal(current.price_step)}
                {current.currency}
              </p>{/if}
            {#if current.candles?.length}
              <div class="catalog-chart">
                <small>{$t('Последние часовые свечи')} · {current.candles.length} · UTC</small>
                <Chart
                  candles
                  height={206}
                  precision={current.price_step?.split('.')[1]?.length || 0}
                  rows={current.candles.map((c: any) => ({
                    time: c[0],
                    open: +c[1],
                    high: +c[2],
                    low: +c[3],
                    close: +c[4],
                  }))}
                />
              </div>
            {/if}
            {#if match}<button
                type="button"
                class="primary"
                on:click={() => run(match, 'Backtest', current)}
              >
                {$t('Бэктест по этим данным')}
              </button>{/if}
          {/if}
          {#if current.stream}<Evaluation run={current} />{/if}
          {#if ['Sandbox', 'Paper', 'Live', 'Shadow'].includes(current.mode)}
            {#key current.id}<Observation {phases} {api} {download} {labels} run={current.id} />{/key}
          {/if}
          {#if current.engine_build}<Engine build={current.engine_build} historical />{/if}
          {#if state.broker_heads.includes(current.id)}
            <button type="button" on:click={() => inspectAccount(current)}>
              {$t('Сверить с брокером')}
            </button>
          {/if}
          {#if current.mode === 'Backtest' && current.phase === 'done' && result?.window && result.fast}
            <button type="button" class="primary" on:click={() => promote(current)}>
              {$t('Сохранить параметры теста')}
            </button>
          {/if}
          <button type="button" on:click={() => edit(current.strategy, true)}>
            {current.selection ? $t('Копировать исходные настройки') : $t('Создать из этой версии')}
          </button>
          {#if ['Data', 'Backtest'].includes(current.mode) && ['starting', 'running', 'stale'].includes(current.phase)}
            <button
              type="button"
              class="danger"
              disabled={current.stopping}
              on:click={() => action('abort', current)}
            >
              {current.stopping ? $t('Остановка…') : actions.abort}
            </button>
          {/if}
          {#if current.archive_error}<p class="warning">
              {$t('Архив заявок может быть неполным. Проверьте свободное место и доступ к базе.')}
            </p>{/if}
          {#if current.error}<p class="warning">{$message(current.error)}</p>{/if}
          {#if !['Data', 'Backtest'].includes(current.mode)}<button
              type="button"
              on:click={() => inspectCommands(current.id)}
            >
              {$t('Команды узлов')}
            </button>{/if}
          {#if current.receipt}<p>
              {$t('Последняя команда ·')}
              {actions[current.receipt.op]} · {$format.clock(current.receipt.at)} · {current.receipt
                .state === 'blocked'
                ? $commandReason(current.receipt.reason)
                : current.receipt.state === 'unknown'
                  ? $t('Результат неизвестен')
                  : $t('Обработана узлом')}
            </p>{/if}
          {#if current.manual}<p>{$t('Ручной режим · сигналы не исполняются')}</p>{/if}
          {#if current.begin && !(current.remaining_ms > 0 || current.startup === 'scheduled')}<p>
              {$t('Начало')}
              {current.begin.replace('T', ' ')}
              {$t('МСК')}
            </p>{/if}
          {#if stoppedExposure(current) && ['Sandbox', 'Live', 'Training', 'Paper'].includes(current.mode)}
            <p class="warning">
              {$t('Узел остановлен. Последние данные робота')} · {$t('Позиция')}
              {current.units ?? '—'}
              {$t('шт.')} · {$t('Активные заявки')}
              {current.orders?.length ?? '—'}
              {#if ['Sandbox', 'Live'].includes(current.mode)}{$t(
                  'Сверьте заявки и позицию у брокера.',
                )}{/if}
            </p>
          {/if}
          {#if current.phase === 'unknown' || current.phase === 'stale'}<p class="warning">
              {$t('Статус узла неизвестен. Сверьте заявки и позиции у брокера перед новым запуском.')}
            </p>{/if}
          {#if live.includes(current)}<div class="row wrap">
              {#each [current.phase === 'paused' && !waitingForStart(current) ? 'resume' : 'pause', 'cancel', 'close', 'stop'] as op}<button
                  type="button"
                  disabled={(op === 'close' && !canPrice(current, op, state.live)) ||
                    (current.mode === 'Live' &&
                      !['stop', 'pause', 'cancel'].includes(op) &&
                      (!state.live || !current.api_online || (current.recovery && op !== 'resume')))}
                  on:click={() => action(op, current)}
                >
                  {actions[op]}
                </button>{/each}
            </div>
            <p>
              {$t('Доступно')}
              {$format.decimal(current.cash)} ₽ · {current.units}
              {$t('шт.')}
            </p>
            <Feed run={current} />{/if}
          {#if current.selection}<p>
              {$t('Обучение')}
              {$format.period(current.selection.training)}{$t('. Результаты по парам периодов')}
            </p>
            {#each current.selection.scores as score}<div class="pair">
                {score.fast} / {score.slow}<span>
                  {$format.decimal(score.net)}
                  {result.currency || 'RUB'}
                </span>
              </div>{/each}
            <p>
              {$t('Проверка')}
              {$format.period(current.selection.test)} · {result.fast}/{result.slow}
            </p>{/if}
          {#if current.mode === 'Backtest' && !current.data}<p>
              {$t('Синтетические цены · результаты не отражают торговлю на бирже')}
            </p>{/if}
          {#if current.gaps}<p class="warning">
              {$t('Внутридневных интервалов длиннее часа —')}
              {current.gaps}{$t('. Проверьте расписание и пропуски.')}
            </p>{/if}
          {#if result && current.mode === 'Backtest'}<div class="stats">
              {#each [['PnL', $format.decimal(result.net_pnl ?? result.net_pnl_rub, ' ' + (result.currency || 'RUB'))], [$t('Просадка'), $format.num(100 * result.max_drawdown) + '%'], ['Sharpe', $format.decimal(result.sharpe)], ['Sortino', $format.decimal(result.sortino)], ['Profit Factor', $format.decimal(result.pf)], [$t('Удержание'), $format.decimal(result.hold_pct, '%')], [$t('Заявки'), result.orders]] as m}<article>
                  {m[0]}
                  <h2>{m[1] ?? '—'}</h2>
                </article>{/each}
            </div>{/if}
          {#if current.mode === 'Data'}
            <button type="button" on:click={() => download(current, 'run')}>
              <Download size={16} />JSON
            </button>
          {:else}
            <div class="row wrap">
              {#if !['Data', 'Backtest'].includes(current.mode)}
                <button type="button" on:click={() => showArchive('run:' + current.id)}>
                  {$t('Архив заявок')}
                </button>
              {/if}
              {#if current.order_log?.length}<button
                  type="button"
                  class:chosen={tab === 'orders'}
                  on:click={() => (tab = 'orders')}
                >
                  {$t('Заявки ·')}
                  {current.order_log.length}
                </button>{/if}
              <button type="button" on:click={() => (tab = 'curve')}>{$t('Капитал')}</button><button
                type="button"
                on:click={() => (tab = 'price')}
              >
                {$t('График')}
              </button><button type="button" on:click={() => (tab = 'fills')}>
                {$t('Сделки')}
              </button><button
                type="button"
                class:chosen={tab === 'history'}
                on:click={() => (tab = 'history')}
              >
                {$t('Решения')}
              </button><button type="button" on:click={() => download(current, 'run')}>
                <Download size={16} />JSON
              </button>
            </div>
            {#if tab === 'orders'}<Orders {api} runs={[current]} historical={true} />
            {:else if (tab === 'curve' || tab === 'price') && current.curve?.length}<Chart
                rows={current.curve.map((v: any) => ({
                  time: v[0],
                  value: +v[tab === 'price' ? 2 : 1],
                }))}
                fills={current.fills}
              />
            {:else if tab === 'history'}
              {#key current.id}<Replay {api} run={current} />{/key}
            {:else}{#each (tab === 'fills' ? current.fills : current.events) || [] as e}<div
                  class="pair"
                >
                  {$format.date(e.time)}
                  {$format.clock(e.time)}<span>
                    {e.message ||
                      (e.side === 'BUY' ? $t('Покупка') : e.side === 'SELL' ? $t('Продажа') : e.side)}
                    {e.reason || (e.qty != null ? $format.decimal(e.qty) : '')}
                    {e.price != null || e.close != null ? $format.decimal(e.price ?? e.close) : ''}
                    {e.fee != null ? $format.decimal(e.fee) : ''}
                  </span>
                </div>{:else}<p>{$t('Нет событий')}</p>{/each}{/if}
          {/if}
        {/if}
        {#if !['detail', 'emergency', 'guide', 'archive', 'node-orders'].includes(modal) && !(modal === 'key' && demo)}
          {#if !demo && (['key', 'risk'].includes(modal) || (modal === 'run' && form.mode === 'Live') || (modal === 'command' && (operation === 'delete' || (current?.mode === 'Live' && !['stop', 'pause', 'cancel'].includes(operation)))))}
            <label>
              {$t('Новый код TOTP')}<input
                required
                inputmode="numeric"
                autocomplete="one-time-code"
                bind:value={code}
              />
            </label>{/if}
          <button
            class="primary center wide"
            disabled={busy ||
              !!tradeChanged ||
              !!preview?.error ||
              storageBlocked ||
              staleLimits ||
              staleVersion ||
              (modal === 'versions' && (!restore || staleHistory)) ||
              mismatch ||
              (localPaper && !state.system.engines.includes('russian')) ||
              (modal === 'run' &&
                form.mode === 'Data' &&
                historyProvider &&
                !state.system.engines.includes(form.engine)) ||
              !canSend ||
              !readyToResume ||
              (modal === 'command' && operation !== 'delete' && current?.id !== focusId) ||
              (modal === 'command' &&
                ['buy', 'sell', 'close', 'replace'].includes(operation) &&
                !canPrice(current, operation, state.live)) ||
              (modal === 'run' &&
                !['Backtest', 'Training'].includes(form.mode) &&
                !supports(form.mode, capabilities, conn, account))}
          >
            {busy
              ? $t('Подождите…')
              : modal === 'versions'
                ? $t('Восстановить как новую версию')
                : modal === 'run'
                  ? $t('Запустить')
                  : modal === 'command'
                    ? $t('Подтвердить')
                    : $t('Сохранить')}
          </button>
        {/if}
        {#if storageBlocked}<p class="red">
            {$t('Дисковый резерв недоступен. Проверьте раздел «Система».')}
          </p>
        {:else if staleLimits}<p class="red">
            {$t('Лимиты изменились. Проверьте текущие значения и повторите подтверждение.')}
          </p>
        {:else if error}<p class="red">{$message(error)}</p>{/if}
      </form>
    </div>
  {/if}
  {#if toast}<div class="toast">{$message(toast)}</div>{/if}
{:else}<main class="auth">{error || 'Nautilus Deck…'}</main>{/if}
