import assert from 'node:assert/strict'
import test from 'node:test'
import { createElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { createServer } from 'vite'
import { messages, translate, readLanguage, saveLanguage, assistantText, decisionText } from '../src/i18n/translate.js'
import { dateLabel, formatDecimal } from '../src/features/business/format.js'
import { responseLanguage } from '../src/services/sarvam.js'

test('both dictionaries cover each UI key and preserve the same placeholders', () => {
  const slots = text => (text.match(/\{\w+\}/g) ?? []).sort()
  for (const [source, pair] of Object.entries(messages)) {
    assert.equal(pair.length, 2)
    for (const [i, locale] of ['te-IN', 'hi-IN'].entries()) {
      assert.match(pair[i], i ? /\p{Script=Devanagari}/u : /\p{Script=Telugu}/u, source)
      assert.deepEqual(slots(pair[i]), slots(source), source)
      assert.equal(translate(locale, source), pair[i])
    }
    assert.equal(translate('en-IN', source), source)
  }
})

test('unknown messages, user substitutions, money and language boundaries', () => {
  const name = 'Home {unit} ₹500.00'
  assert.ok(translate('te-IN', 'Account, {name}', { name }).endsWith(name))
  assert.equal(translate('hi-IN', 'Provider message 16'), 'Provider message 16')
  assert.equal(translate('hi-IN', 'credit_sale'), 'credit_sale')
  const t = translate.bind(null, 'te-IN')
  assert.equal(decisionText(t, 'Provider message 16'), 'Provider message 16')
  assert.equal(decisionText(t, 'Additional material funding required: 199.30.'), 'సామగ్రికి ఇంకా అవసరమైన మొత్తం 199.30.')
  assert.equal(formatDecimal('1234567891234567.50', true), '₹1,23,45,67,89,12,34,567.50')
  assert.notEqual(dateLabel('2026-01-18', 'UTC', 'te-IN'), dateLabel('2026-01-18', 'UTC', 'en-IN'))
  assert.equal(responseLanguage(assistantText('te-IN', 'What else happened in your business?'), 'te-IN'), 'te-IN')
  assert.equal(responseLanguage('Hello', 'hi-IN'), null)
})

test('only an allowed language is persisted, with private browsing fallback', t => {
  const old = Object.getOwnPropertyDescriptor(globalThis, 'localStorage')
  const data = new Map()
  Object.defineProperty(globalThis, 'localStorage', { configurable: true, value: {
    getItem: key => data.get(key), setItem: (key, value) => data.set(key, value),
  } })
  t.after(() => {
    if (old) Object.defineProperty(globalThis, 'localStorage', old)
    else delete globalThis.localStorage
  })
  assert.equal(readLanguage(), 'en-IN')
  assert.equal(readLanguage(null), null)
  assert.equal(data.size, 0)
  data.set('sakhi.language', 'unsupported')
  assert.equal(readLanguage(null), null)
  saveLanguage('en-IN')
  assert.equal(readLanguage(null), 'en-IN')
  saveLanguage('te-IN')
  saveLanguage('user input')
  assert.deepEqual([...data], [['sakhi.language', 'te-IN']])
  assert.equal(readLanguage(), 'te-IN')
  globalThis.localStorage.getItem = () => { throw Error() }
  assert.equal(readLanguage(null), null)
  assert.equal(readLanguage(), 'en-IN')
})

test('rendered screens use the selected language without translating business or user text', async () => {
  const server = await createServer({
    server: { middlewareMode: true, hmr: false, watch: null },
    optimizeDeps: { noDiscovery: true },
  })
  try {
    const { Language } = await server.ssrLoadModule('/src/i18n/language.js')
    for (const locale of ['en-IN', 'te-IN', 'hi-IN']) {
      const render = async (path, props = {}, component = 'default') => {
        const View = (await server.ssrLoadModule('/src/' + path + '.jsx'))[component]
        return renderToStaticMarkup(createElement(Language.Provider, { value: locale },
          createElement(View, { locale, ...props })))
      }
      const t = key => translate(locale, key)
      assert.ok((await render('components/layout/NavItems')).includes(t('My Business')))
      assert.ok((await render('pages/Home')).includes(t('How can I help?')))
      assert.ok((await render('pages/Onboarding')).includes(t('Business setup')))
      assert.ok((await render('components/ui/OtpInput', { value: '01' })).includes(t('Verification code')))
      assert.ok((await render('components/ui/MessageBubble', { role: 'user', text: 'Home' })).includes('Home'))
      const product = { id: 'product', name: 'Home', unit: 'jars' }
      const reading = value => ({ value, state: 'confirmed' })
      const request = { data: {
        product_id: product.id, available_cash: reading('1490.00'),
        recorded_inventory: reading('12'), outstanding_receivables: reading('300.00'),
      } }
      const balances = await render('features/business/Snapshot', { product, request }, 'Snapshot')
      assert.ok(balances.includes(t('Cash in hand')) && balances.includes('₹1,490.00'))
      assert.ok(balances.includes('Home') && balances.includes('12'))
      const stock = await render('features/reconcile/Stock', {
        state: { product, count: '0' }, check: {}, balances: request,
      }, 'Count')
      assert.ok(stock.includes(t('Check my stock')) && stock.includes('Home'))
      const terms = await render('features/decide/Forms', {
        product, order: { quantity: '40', unit_selling_price: '130.00', deadline: '2027-01-12T18:29:00Z' },
      }, 'Terms')
      assert.ok(terms.includes(t('Delivery deadline')) && terms.includes('₹130.00'))
      const options = await render('components/ui/ClarificationOptions', {
        options: [{ value: 'product', raw: true, label: 'Home' }, { value: 'cash_sale', label: 'Paid in full' }],
      })
      assert.ok(options.includes('Home') && options.includes(t('Paid in full')))
      const understand = await render('pages/Understand')
      const home = await render('pages/Home')
      const audio = locale !== 'hi-IN'
      assert.equal(understand.includes(t('Tap to talk to SAKHI')), audio)
      assert.equal(understand.includes(t('Speak instead of typing')), audio)
      assert.equal(home.includes(t('Talk to SAKHI')), audio)
      const clarification = await render('features/understand/Clarification', {
        question: { field: 'amount', draft: { id: 'd' }, notes: ['raw_conflict'], originalNotes: ['raw_question'] },
      })
      assert.doesNotMatch(clarification, /raw_conflict|raw_question|Original questions/)
      assert.ok(clarification.includes(t('Continue')))
      const voice = await render('features/voice/VoiceInput')
      assert.ok(voice.includes(t('Type instead')))
      if (locale === 'hi-IN') assert.ok(!voice.includes(t('Start recording')))
    }
  } finally { await server.close() }
})
