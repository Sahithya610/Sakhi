import { translate } from '../../i18n/translate.js'
import { spokenCount } from './spokenAnswer.js'
import { validCount, zero } from '../reconcile/rules.js'

export const stockLabels = {
  count: 'In total', more: 'More', production: 'I made more stock', stock_received: 'I received stock',
}

export function stockOptions(stock) {
  if (stock.quantity == null) return []
  if (stock.kind === 'ambiguous') return zero(stock.quantity) ? ['count'] : ['count', 'more']
  return stock.kind === 'more' ? ['production', 'stock_received'] : []
}

export function stockText(stock, locale) {
  const t = (key, values) => translate(locale, key, values)
  if (stock.kind === 'historical') return t('That was an earlier count. Tell me how much you have now to check current stock.')
  if (stock.quantity == null) return t('What quantity should I use?') + ' ' + stock.product + ' · ' + stock.unit
  const recorded = t('Recorded stock for {product_name} is {value} {unit}.',
    { product_name: stock.product, value: stock.recorded, unit: stock.unit })
  const prompt = stock.kind === 'count' ? 'Check the current total of {quantity} {unit}.'
    : stock.kind === 'more' ? 'Did you make or receive the extra {quantity} {unit}?'
      : 'Do you mean {quantity} {unit} in total, or {quantity} {unit} more?'
  return recorded + ' ' + t(prompt, stock)
}

const answers = {
  count: ['total', 'in total', 'altogether', 'that is the total', 'మొత్తం', 'mottam', 'कुल', 'कुल मिलाकर', 'kul', 'ಒಟ್ಟು', 'ottu'],
  more: ['more', 'extra', 'additional', 'ఇంకా', 'అదనంగా', 'inka', 'और', 'अतिरिक्त', 'aur', 'ಹೆಚ್ಚು', 'ಇನ್ನೂ', 'hecchu'],
  production: ['made', 'produced', 'production', 'i made it', 'i made', 'i produced', 'i produced it', 'తయారు చేశాను', 'చేశాను', 'tayaru chesanu', 'मैंने बनाया', 'बनाया', 'banaya', 'ಮಾಡಿದೆ', 'ತಯಾರಿಸಿದೆ', 'madide'],
  stock_received: ['received', 'received stock', 'i received it', 'i received', 'అందింది', 'వచ్చింది', 'vachindi', 'मिला', 'माल मिला', 'mila', 'ಬಂತು', 'ಸಿಕ್ಕಿತು', 'banditu'],
}

// Typed and transcribed replies use the same whole-answer checks. A repeated
// quantity must agree with the original, including its registered unit.
export function stockAnswer(stock, text, locale) {
  const value = text.normalize('NFC').trim().toLowerCase().replace(/[.!।]+$/u, '').trim()
  const product = { name: stock.product, unit: stock.unit }
  if (stock.quantity == null) {
    const quantity = spokenCount(value, product)
    return validCount(quantity) ? { ...stock, quantity, kind: zero(quantity) ? 'count' : stock.kind } : null
  }
  const same = phrase => {
    const quantity = spokenCount(phrase, product)
    return validCount(quantity) && quantity.replace(/(\.\d*?)0+$/, '$1').replace(/\.$/, '') ===
      stock.quantity.replace(/(\.\d*?)0+$/, '$1').replace(/\.$/, '')
  }
  const choices = stockOptions(stock)
  if (choices.includes('more')) choices.push('production', 'stock_received')
  for (const kind of choices) {
    for (const word of [...answers[kind], translate(locale, stockLabels[kind]).toLowerCase()]) {
      if (value === word || (value.endsWith(' ' + word) && same(value.slice(0, -word.length).trim())) ||
          (value.startsWith(word + ' ') && same(value.slice(word.length).trim()))) return { ...stock, kind }
    }
  }
  return null
}
