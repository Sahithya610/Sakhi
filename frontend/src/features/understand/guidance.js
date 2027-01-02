import { translate } from '../../i18n/translate.js'
import { formatDecimal } from '../business/format.js'
import { copy } from './guidanceCopy.js'

const labels = {
  sales: 'Total sales', upfront: 'Received at sale', later: 'Udhaar collected later',
  spent: 'Expenses', net: 'Net cash movement', cash: copy.cashNow, due: 'Current Udhaar across all sales',
  ...Object.fromEntries(['count', 'made', 'sold', 'damaged', 'recorded', 'orders', 'capacity', 'materials', 'batch'].map(k => [k, copy[k]])),
}
const notes = { ...copy, profit: copy.profitNote, all: 'All recorded activity' }
const numeric = /^-?\d+(\.\d+)?$/
export function spokenGuidance(text, choices, locale) {
  if (!text || !choices?.length) return text
  const expanded = [text, ...choices.map(key => translate(locale, copy[key]))].join('\n')
  return [...expanded].length <= 1000 ? expanded : text
}

const list = (items, max, valid) => Array.isArray(items) && items.length <= max && items.every(valid)
const spanValid = dates => dates == null || Array.isArray(dates) && dates.length === 2 &&
  dates.every(day => /^\d{4}-\d\d-\d\d$/.test(day))
export function validGuidance(answer) {
  return /^guide_(goal|sales|stock|cash|credit|performance|costs|profit|waste|plan|more)_query$/.test(answer.metric) &&
    spanValid(answer.dates) && spanValid(answer.baseline) &&
    list(answer.facts, 10, f => Object.hasOwn(labels, f.key) && typeof f.value === 'string' &&
      (f.key === 'count' ? /^\d{4}-\d\d-\d\d · \d+(\.\d+)?$/.test(f.value) : numeric.test(f.value)) &&
      [f.previous, f.change, f.percent].every(v => v == null || typeof v === 'string' && numeric.test(v))) &&
    list(answer.tips, 3, k => Object.hasOwn(copy, k)) && list(answer.notes, 10, k => Object.hasOwn(notes, k)) &&
    list(answer.choices, 6, k => Object.hasOwn(copy, k))
}

export function guidanceText(answer, locale) {
  const t = key => translate(locale, key)
  if (['guide_goal_query', 'guide_more_query'].includes(answer.metric)) return t(copy.goal)
  if (answer.notes.includes('dates')) return t(copy.dates)
  const lines = [t(copy.intro)]
  const span = ([a, b]) => a === b ? a : a + ' – ' + b
  if (answer.dates) lines.push(span(answer.dates))
  if (answer.baseline) lines.push(t(copy.compareLabel) + ' ' + span(answer.baseline))
  if (answer.product_name) lines.push(answer.product_name)
  const facts = []
  for (const f of answer.facts) {
    const quantity = ['made', 'sold', 'damaged', 'recorded', 'count', 'capacity', 'batch'].includes(f.key)
    const show = value => f.key === 'count' ? value : formatDecimal(value, !quantity && f.key !== 'orders')
    let text = t(labels[f.key]) + ' · ' + show(f.value)
    if (quantity) text += ' ' + answer.unit
    if (f.change != null) {
      text += ' (' + t(copy.compareLabel) + ' ' + show(f.previous) + ', ' + t(copy.change) + ' ' + show(f.change)
      if (f.percent != null) text += ', ' + f.percent + '%'
      text += ')'
    }
    facts.push(text)
  }
  const planning = answer.metric === 'guide_plan_query'
  const question = planning && answer.notes.find(key => ['costMissing', 'capacityMissing'].includes(key))
  const warnings = answer.notes.filter(key => !['costMissing', 'capacityMissing'].includes(key)).map(key => t(notes[key]))
  const tips = answer.tips.map(k => '• ' + t(copy[k]))
  if (planning && !question && answer.product_id) warnings.push(t(copy.details))
  const render = () => [...lines, ...facts, ...warnings, '', t(copy.tips), ...tips, t(copy[question || 'next'])].join('\n')
  // Preserve dates and caveats. Never cut through an amount or unit.
  const tooLong = () => [...render()].length > 1000
  while (tooLong() && tips.length > 1) tips.pop()
  while (tooLong() && facts.length > 1) facts.pop()
  return render()
}
