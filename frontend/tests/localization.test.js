import assert from 'node:assert/strict'
import test from 'node:test'
import { createElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { createServer } from 'vite'
import { messages, translate, readLanguage, saveLanguage, assistantText, decisionText } from '../src/i18n/translate.js'
import { dateLabel, formatDecimal } from '../src/features/business/format.js'
import { responseLanguage } from '../src/services/sarvam.js'
import { languages } from '../src/i18n/locales.js'
import kannada from '../src/i18n/kannada.js'
import { queryText } from '../src/features/understand/queryAnswers.js'

test('Kannada covers the source catalogue and preserves user values and API identifiers', () => {
  assert.deepEqual(languages.map(item => item.locale), ['en-IN', 'te-IN', 'hi-IN', 'kn-IN'])
  assert.deepEqual(Object.keys(kannada).sort(), Object.keys(messages).sort())
  const name = 'ಹೋಮ್ Home {unit} ₹12.050'
  assert.ok(translate('kn-IN', 'Account, {name}', { name }).endsWith(name))
  assert.equal(translate('kn-IN', 'credit_sale'), 'credit_sale')
  assert.ok(translate('kn-IN', 'How many {unit} in one batch?', { unit: 'Home' }).includes('Home'))
})

test('all dictionaries cover each UI key and preserve the same placeholders', () => {
  const slots = text => (text.match(/\{\w+\}/g) ?? []).sort()
  for (const [source, pair] of Object.entries(messages)) {
    assert.equal(pair.length, 3)
    for (const [i, locale] of ['te-IN', 'hi-IN', 'kn-IN'].entries()) {
      assert.match(pair[i], [/\p{Script=Telugu}/u, /\p{Script=Devanagari}/u, /\p{Script=Kannada}/u][i], source)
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
  assert.equal(responseLanguage('Hello', 'hi-IN'), 'en-IN')
  assert.equal(responseLanguage('Hello', 'kn-IN'), 'en-IN')
  assert.equal(responseLanguage('ಕನ್ನಡ', 'en-IN'), 'kn-IN')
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
  saveLanguage('kn-IN')
  assert.equal(readLanguage(null), 'kn-IN')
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
    for (const locale of ['en-IN', 'te-IN', 'hi-IN', 'kn-IN']) {
      const render = async (path, props = {}, component = 'default') => {
        const View = (await server.ssrLoadModule('/src/' + path + '.jsx'))[component]
        return renderToStaticMarkup(createElement(Language.Provider, { value: locale },
          createElement(View, { locale, ...props })))
      }
      const t = key => translate(locale, key)
      const answers = [
        { metric: 'cash_query', period: 'current', state: 'unknown' },
        { metric: 'inventory_query', period: 'current', state: 'confirmed',
          product_name: 'Mango Pickle', unit: 'kg', value: '1.125' },
        { metric: 'sales_query', period: 'range', state: 'confirmed', value: '650.00',
          start_date: '2026-12-01', end_date: '2026-12-15' },
      ]
      const text = queryText({ drafts: [], answers }, locale)
      const answerCard = await render('components/ui/MessageBubble', { role: 'assistant', answer: true,
        id: 1, text, speech: { playback: { status: 'idle' } } })
      for (const item of ['Mango Pickle', '1.125', 'kg', '₹650.00', '2026-12-01',
        '2026-12-15', t('Listen to Sakhi'), t('Current figures')]) assert.ok(answerCard.includes(item))
      assert.equal(answerCard.includes('Available cash is unknown'), locale === 'en-IN')
      assert.ok(!answerCard.includes(t('Confirm')))
      assert.ok(queryText({ drafts: [{}], answers }, locale).includes(t('These figures exclude pending changes.')))
      const header = await render('components/layout/Header')
      assert.ok(header.includes('ಕನ್ನಡ') && header.includes(t('Preferred language')))
      const chooser = await render('pages/ChooseLanguage')
      for (const { name, heading } of languages) assert.ok(chooser.includes(name) && chooser.includes(heading))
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
      for (const phrase of ['I sold something today', 'I spent money on my business',
        'Someone paid me today', 'I want to add stock']) {
        assert.ok(understand.includes(t(phrase)), phrase)
      }
      assert.ok(understand.includes('aria-label="' + t('Send message') + '"'))
      assert.ok(understand.includes('>' + t('Send message') + '</span>'))
      const review = { discrepancy: reading('5'), explained_discrepancy: reading('5'),
        unresolved_discrepancy: reading('0'), expected_stock: reading('2'),
        observation: { quantity: '7' }, draft_ids: ['d'], confirmation_status: 'pending' }
      const state = { review, product, items: [{}], text: '5 jars', removed: [] }
      const difference = await render('features/reconcile/Stock', { state }, 'Difference')
      assert.ok(difference.includes('0 ' + t('of') + ' 5 jars'))
      for (const source of [null, { id: 'u' }]) {
        const composer = await render('features/reconcile/Explanations', {
          state: { ...state, source, items: [], review: { ...review, draft_ids: [] } }, check: {},
        })
        assert.ok(composer.includes(t(source ? 'Try again' : 'Send message')))
      }
      const home = await render('pages/Home')
      assert.equal(understand.includes(t('Tap to talk to SAKHI')), true)
      assert.equal(understand.includes(t('Speak instead of typing')), true)
      assert.equal(home.includes(t('Talk to SAKHI')), true)
      const clarification = await render('features/understand/Clarification', {
        question: { field: 'amount', draft: { id: 'd' }, notes: ['raw_conflict'], originalNotes: ['raw_question'] },
      })
      assert.doesNotMatch(clarification, /raw_conflict|raw_question|Original questions/)
      assert.ok(clarification.includes(t('Continue')))
      const fields = { event_type: 'credit_sale', amount: '650.00', received: '400.00',
        product_id: product.id, quantity: '5', occurred_at: '2025-01-01' }
      const draft = { fields, status: 'pending', corrections: [], id: 'sale' }
      const batch = { drafts: [draft], original_sales: {}, proposals: [], clarifications: [] }
      const card = await render('features/understand/DraftReview', {
        messages: [{ id: 1, batch }], catalog: { products: [{ ...product, is_active: true }] },
      })
      for (const key of ['Partially paid', 'Actual amount received (₹)', 'Still owed (₹)', 'Confirm sale and payment']) {
        assert.ok(card.includes(t(key)), key)
      }
      assert.ok(card.includes('₹400.00') && card.includes('₹250.00'))
      const receipt = await render('features/understand/Clarification', { question: { field: 'received', draft } })
      assert.ok(receipt.includes(t('Actual amount received (₹)')))
      if (locale !== 'en-IN') assert.notEqual(t('How much money did you actually receive?'), 'How much money did you actually receive?')
      const voice = await render('features/voice/VoiceInput')
      assert.ok(voice.includes(t('Type instead')))
      assert.ok(voice.includes(t('Start recording')))
    }
  } finally { await server.close() }
})
