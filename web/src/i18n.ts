import { derived, writable } from 'svelte/store'
import english from './en.json'

type Language = 'ru' | 'en'
function preference(): Language {
  try {
    if (localStorage.lang === 'en') return 'en'
  } catch {
    /* Offline files may have storage disabled. */
  }
  return 'ru'
}
export const language = writable<Language>(preference())
language.subscribe((lang) => {
  document.documentElement.lang = lang
  try {
    localStorage.lang = lang
  } catch {
    /* Keep the current selection in memory. */
  }
})
export function toggleLanguage() {
  language.update((lang) => (lang === 'ru' ? 'en' : 'ru'))
}
export const t = derived(
  language,
  (lang) => (source: string) =>
    lang === 'en' && Object.hasOwn(english, source)
      ? english[source as keyof typeof english].trim()
      : source,
)

export const format = derived(language, (lang) => {
  const locale = lang === 'en' ? 'en-GB' : 'ru-RU'
  const timeZone = 'Europe/Moscow'
  const clock = new Intl.DateTimeFormat(locale, { timeZone, timeStyle: 'medium', hourCycle: 'h23' })
  const date = new Intl.DateTimeFormat(locale, {
    timeZone,
    day: '2-digit',
    month: '2-digit',
    year: 'numeric',
  })
  const whole = new Intl.NumberFormat(locale, { maximumFractionDigits: 0 })
  const numbers = new Map<number, Intl.NumberFormat>()
  return {
    locale,
    period: (dates: string[]) =>
      dates
        .map((day) => {
          const ms = Date.parse(day + 'T00:00:00Z')
          return Number.isFinite(ms) ? date.format(ms) : '—'
        })
        .join(' — '),
    price: (value: unknown) => {
      if (value == null || value === '') return '—'
      const raw = String(value)
      const match = raw.match(/^(-?)(\d+)(?:\.(\d+))?$/)
      if (!match) return raw
      return (
        match[1] +
        whole.format(BigInt(match[2])) +
        (lang === 'ru' ? ',' : '.') +
        (match[3] || '').padEnd(2, '0')
      )
    },
    amount: (raw: string) => {
      const [wholePart, fraction] = raw.split('.')
      return (
        (wholePart.startsWith('-') ? '-' : '') +
        whole.format(BigInt(wholePart.replace(/^-/, ''))) +
        (lang === 'ru' ? ',' : '.') +
        fraction
      )
    },
    // Preserve arbitrary decimal precision and the currency suffix sent by the engine.
    decimal: (value: unknown, suffix = '') => {
      if (value == null || value === '') return '—'
      const raw = String(value)
      return (lang === 'ru' ? raw.replace(/^(-?\d+)\.(\d+)(?=\s|$)/, '$1,$2') : raw) + suffix
    },
    clock: (ts: number) => clock.format(ts * 1000),
    date: (ts: number) => date.format(ts * 1000),
    num: (n: unknown, d = 2) => {
      let format = numbers.get(d)
      if (!format) {
        format = new Intl.NumberFormat(locale, { minimumFractionDigits: d, maximumFractionDigits: d })
        numbers.set(d, format)
      }
      return format.format(Number(n))
    },
  }
})

// Translate Deck's own messages only. Keep broker and engine diagnostics intact.
export const message = derived(t, (translate) => (raw: string) => {
  const source = raw.replace(/^Error: /, '')
  const failure = source.match(/^(\w+Error: )(.+)$/)
  if (failure) return failure[1] + translate(failure[2])
  const fields = 'Проверьте поля •'
  const startup = '· проверьте установку движка и версии зависимостей'
  if (source.startsWith(fields)) return translate(fields) + source.slice(fields.length)
  if (source.endsWith(startup)) return source.slice(0, -startup.length) + translate(startup)
  return translate(source)
})

// Only node command receipts carry these stable worker diagnostics.
const refusals = new Map<string, string>([
  ['Timeout', 'Команда просрочена. До начала обработки прошло больше 8 секунд.'],
  ['API supervision interrupted', 'Прервалась связь узла с API. Проверьте состояние робота.'],
  ['Paused', 'Робот на паузе.'],
  ['Stale quote', 'Нет свежей котировки для выполнения команды.'],
  ['Daily profile expired', 'Срок действия дневного профиля истёк.'],
  ['Quantity or lot', 'Проверьте количество и размер лота.'],
  ['Before scheduled start', 'Время запуска ещё не наступило.'],
  ['Startup check pending', 'Дождитесь завершения проверки при запуске.'],
  ['Node failure', 'Ошибка торгового узла. Проверьте журнал.'],
  ['Order no longer active', 'Заявка больше не активна.'],
  ['Recovery state changed', 'Состояние узла изменилось. Повторите сверку.'],
  ['Awaiting reconciliation review', 'Сначала проверьте результаты сверки.'],
  ['Trade state changed', 'Изменились позиция, деньги или заявки. Откройте форму заново.'],
  ['Price off tick', 'Цена не кратна шагу цены.'],
  ['Order pending', 'Дождитесь обработки предыдущей заявки.'],
  ['Trading window closed', 'Время торговли закончилось.'],
  ['Paused or position cap', 'Робот на паузе или превышен лимит позиции.'],
  ['Uncovered sale', 'Для продажи не хватает бумаг.'],
])
export const commandReason = derived(message, (localize) => (reason: string) =>
  localize(refusals.get(reason) ?? reason),
)
