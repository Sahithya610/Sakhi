import { languages as options } from './locales.js'

const languages = options.map(option => option.locale)
export const messages = Object.create(null)
const loaded = new Set(['en-IN'])

export function languageReady(locale) {
  return loaded.has(locale)
}

export async function loadLanguage(locale) {
  if (languageReady(locale)) return
  if (!languages.includes(locale)) throw new Error('Unsupported language')
  // Telugu and Hindi are maintained in pairs. Merge by key so concurrent
  // imports can finish in either order without replacing another language.
  const single = locale === 'kn-IN'
  const { default: table } = single ? await import('./kannada.js') : await import('./teluguHindi.js')
  for (const [key, value] of Object.entries(table)) {
    const row = messages[key] ??= []
    if (single) row[2] = value
    else [row[0], row[1]] = value
  }
  if (single) loaded.add(locale)
  else {
    loaded.add('te-IN')
    loaded.add('hi-IN')
  }
}

// Server rendering and Node consumers translate synchronously without App.
if (import.meta.env?.SSR !== false) {
  await Promise.all([loadLanguage('te-IN'), loadLanguage('kn-IN')])
}

const preference = 'sakhi.language'

export function readLanguage(fallback = languages[0]) {
  try {
    const value = localStorage.getItem(preference)
    if (languages.includes(value)) return value
  } catch { /* Storage can be unavailable in private browsing. */ }
  return fallback
}

export function saveLanguage(locale) {
  if (!languages.includes(locale)) return
  try { localStorage.setItem(preference, locale) } catch { /* Keep the in-memory choice. */ }
}

// Only UI copy goes through this function. Substitutions are opaque values.
export function translate(locale, source, values) {
  if (typeof source !== 'string') return source
  const index = languages.indexOf(locale) - 1
  const key = source.trim()
  const quantity = /^Quantity \((.+)\)$/.exec(key)
  if (quantity && !values) return translate(locale, 'Quantity ({unit})', { unit: quantity[1] })
  const wait = /^Please wait (\d+) seconds before trying again\.$/.exec(key)
  if (wait && !values) return translate(locale, 'Please wait {seconds} seconds before trying again.', { seconds: wait[1] })
  const translated = Object.hasOwn(messages, key) ? messages[key][index] : null
  const template = translated ? source.replace(key, () => translated) : source
  return values ? template.replace(/\{(\w+)\}/g, (match, name) => values[name] ?? match) : template
}

export function assistantText(locale, text) {
  if (!text || locale === 'en-IN') return text
  const activity = /^Activity (\d+) is ready for review\. It hasn’t been recorded yet\.$/.exec(text)
  const refresh = /^I’ve refreshed the details for activity (\d+)\.$/.exec(text)
  if (activity) return translate(locale, 'Activity') + ' ' + activity[1] + ' ' + translate(locale, 'is ready for review. It hasn’t been recorded yet.')
  if (refresh) return translate(locale, 'I’ve refreshed the details for activity') + ' ' + refresh[1]
  return translate(locale, text)
}

// Match only known decision templates. Keep provider wording and decimals intact otherwise.
export function decisionText(t, text) {
  const number = text.match(/\d+(?:\.\d+)?/)
  if (!number) return t(text)
  const template = text.replace(number[0], '{n}')
  return Object.hasOwn(messages, template) ? t(template, { n: number[0] }) : text
}
