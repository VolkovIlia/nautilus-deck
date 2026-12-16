import {
  LayoutDashboard,
  Wallet,
  ChartCandlestick,
  Bot,
  ClipboardList,
  FlaskConical,
  Database,
  ShieldCheck,
  ScrollText,
  Cable,
  Settings2,
} from '@lucide/svelte'
export const icons = [
  LayoutDashboard,
  Wallet,
  Bot,
  ChartCandlestick,
  ClipboardList,
  FlaskConical,
  Database,
  ShieldCheck,
  ScrollText,
  Cable,
  Settings2,
]
export const nav = [
  'Обзор',
  'Портфель',
  'Стратегии',
  'Рынок',
  'Заявки',
  'Лаборатория',
  'Данные',
  'Риски',
  'События',
  'Подключения',
  'Система',
]
export const formats = ['1Д', '1Н', '1М', '3М', '1Г']
export const money = (m: any) => Number(m?.units || 0) + Number(m?.nano || 0) / 1e9
export function wave(seed: number, count: number) {
  let val = 0
  return Array.from({ length: count }, (_, i) => {
    seed = (Math.imul(seed, 1664525) + 1013904223) >>> 0
    val += (seed / 4294967296 - 0.455) * 2
    return val + Math.sin(i / 9) * 0.8
  })
}
export function sample(span: number) {
  const a = wave(847 + span, 240),
    now = Math.floor(Date.now() / 60000) * 60
  return a.map((v, i) => ({
    time: now - (239 - i) * [360, 2520, 10800, 32400, 131400][span],
    value: 1248530.42 + (v - a[239]) * [460, 1100, 2850, 5300, 8900][span],
  }))
}
export const demoPositions = [
  ['SBER', 'Сбербанк', 1200, 307.41, 315.82, '#32b677'],
  ['GAZP', 'Газпром', 1800, 129.54, 127.2, '#2283db'],
  ['LKOH', 'Лукойл', 40, 6224, 6481, '#ed414d'],
  ['YDEX', 'Яндекс', 45, 4100, 4276, '#eb633d'],
]
export const tips = [
  [
    'Подключите счёт',
    'В разделе «Подключения» выберите Sandbox или Production. Для наблюдения достаточно токена чтения. После сохранения выберите доступный счёт. В демо ключи отключены.',
  ],
  [
    'Настройте робота',
    'Откройте «Стратегии», выберите шаблон и настройте тикер, сигнал, периоды и отступ лимитной цены. Сохранение создаёт новую версию.',
  ],
  [
    'Проверьте на истории',
    'В «Лаборатории» запустите Backtest. Учебные свечи доступны без ключа. Для исследования рынка загрузите историю в «Данных» с запасом 14 дней для прогрева. Сравните результаты на отдельном периоде.',
  ],
  [
    'Запустите симуляцию',
    'Paper и Shadow используют данные Т-Банка с локальным исполнением. Sandbox требует отдельного профиля счёта на сервере. Откройте запуск, чтобы увидеть решения и исполнения.',
  ],
  [
    'Контролируйте Live',
    'Настройте лимиты и профиль на сервере по руководству. Live требует подтверждения счёта и нового кода TOTP. Пауза оставляет заявки активными. Перед остановкой проверьте позиции и отмены у брокера.',
  ],
]
