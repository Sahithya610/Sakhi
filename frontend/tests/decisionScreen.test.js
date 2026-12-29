import assert from 'node:assert/strict'
import test from 'node:test'
import { createServer } from 'vite'
import { createElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { translate } from '../src/i18n/translate.js'
import { createAdvisor } from '../src/features/decide/advisor.js'
import { orderDemo, sampleCost, sampleTerms } from '../src/previews/orderDemo.js'

test('decision leads with localized advice, isolates preview speech and preserves final approval', async t => {
  const server = await createServer({ server: { middlewareMode: true, hmr: false, ws: false, watch: null },
    optimizeDeps: { noDiscovery: true } })
  t.after(() => server.close())
  const { Decision } = await server.ssrLoadModule('/src/features/decide/Decision.jsx')
  const { Language } = await server.ssrLoadModule('/src/i18n/language.js')
  const demoOrder = orderDemo()
  const advisor = createAdvisor(demoOrder.business, demoOrder.api)
  await advisor.start()
  advisor.input({ page: 'costReview', cost: sampleCost, returnTo: 'welcome' })
  await advisor.saveProfile()
  advisor.input({ page: 'orderReview', order: sampleTerms() })
  await advisor.check()
  const state = advisor.snapshot()
  for (const locale of ['en-IN', 'te-IN', 'hi-IN']) {
    const tr = translate.bind(null, locale)
    const render = (demo = false, page = 'result') => renderToStaticMarkup(
      createElement(Language.Provider, { value: locale }, createElement(Decision, {
        advisor, demo, state: { ...state, page },
      })))
    const html = render()
    assert.ok(html.includes(tr('Next step')))
    assert.ok(html.indexOf('<h1') < html.indexOf(tr('Expected sales before costs')))
    assert.ok(html.includes(tr('Advance already received')))
    assert.ok(html.includes('₹199.34'))
    assert.equal(html.includes(tr('Listen to Sakhi')), locale !== 'hi-IN')
    assert.ok(!render(true).includes(tr('Listen to Sakhi')))
    const final = render(false, 'accept')
    assert.ok(final.includes(tr('Confirm acceptance')))
    assert.match(final, /type="checkbox"/)
    assert.match(final, /disabled=""/)
  }
})
