import { useRef, useState } from 'react'
import AppLayout from '../components/layout/AppLayout'
import Home from '../pages/Home'
import MyBusiness from '../pages/MyBusiness'

const product = { id: 'pickle', name: 'Mango pickle', unit: 'Jars' }
const business = { id: 'demo', name: 'Lakshmi Pickles', opening_cash: '1500.50' }
const confirmed = value => ({ state: 'confirmed', value })
const snapshot = {
  product_id: product.id,
  available_cash: confirmed('2450.50'),
  recorded_inventory: confirmed('24'),
  outstanding_receivables: { state: 'estimated', value: '250.00' },
}

// Illustrative whole-rupee activities, one per day from 10 to 22 December.
const entries = [
  ['opening_stock', 20],
  ['production', 10],
  ['cash_sale', 2, 200],
  ['credit_sale', 5, 400],
  ['credit_repayment', null, 150],
  ['advance', null, 200],
  ['expense', null, 100],
  ['gift', 1],
  ['advance', null, 100],
  ['order_acceptance'],
  ['cash_sale', 2, 500],
  ['expense', null, 100],
  ['production', 4],
].map(([event_type, quantity, amount], index) => ({
  id: String(index), event_type, occurred_at: '2026-12-' + (10 + index),
  quantity: quantity?.toString() ?? null, product_id: quantity ? product.id : null,
  amount: amount?.toFixed(2) ?? null,
}))

async function delay(signal) {
  await new Promise(resolve => setTimeout(resolve, 300))
  signal.throwIfAborted()
}

const demo = {
  // Every read is fresh. There is no session or cache to clear.
  clear() {},
  async setup(signal) {
    await delay(signal)
    return { business, product }
  },
  async summary(signal) {
    await delay(signal)
    return snapshot
  },
  async readRecords(id, { start, end, size, before }, signal) {
    await delay(signal)
    const period = entries.filter(({ occurred_at: day }) => (!start || day >= start) && (!end || day <= end))
    const stop = before ?? period.length
    const offset = Math.max(0, stop - size)
    const matching = type => period.filter(entry => entry.event_type === type)
    const sum = type => matching(type).reduce((total, entry) => total + Number(entry.amount), 0)
    const cash = sum('cash_sale')
    const repayments = sum('credit_repayment')
    const advances = sum('advance')
    const expenses = sum('expense')
    const production = matching('production').reduce((total, entry) => total + Number(entry.quantity), 0)
    return {
      business_id: id, business_name: business.name,
      designation: 'Illustrative business records', generated_at: new Date().toISOString(),
      timezone: 'Asia/Kolkata', start_date: start || null, end_date: end || null,
      confirmed_activity: {
        cash_sales: cash.toFixed(2), credit_sales: sum('credit_sale').toFixed(2),
        repayments: repayments.toFixed(2), advances: advances.toFixed(2), expenses: expenses.toFixed(2),
        net_cash_movement: (cash + repayments + advances - expenses).toFixed(2),
        orders_accepted: matching('order_acceptance').length,
      },
      current: {
        available_cash: snapshot.available_cash,
        outstanding_receivables: snapshot.outstanding_receivables,
        accepted_orders: 1, pending_checks: 0, fulfilled_orders: 0, cancelled_orders: 0,
      },
      products: [{ ...product, product_id: product.id, period_production: String(production),
        current_recorded_inventory: snapshot.recorded_inventory }],
      total_events: period.length, offset, limit: size, events: period.slice(offset, stop).reverse(),
    }
  },
}

export default function MyBusinessPreview() {
  const [page, setPage] = useState('My Business')
  const [locale, setLocale] = useState('en-IN')
  const [notice, setNotice] = useState('')
  const main = useRef(null)

  function navigate(next) {
    if (next === 'My Business' || next === 'Home') {
      setPage(next)
      setNotice('')
    } else {
      setNotice('Only Home and My Business are available in this preview.')
    }
    window.scrollTo(0, 0)
    main.current?.focus({ preventScroll: true })
  }

  return (
    <AppLayout page={page} navigate={navigate} mainRef={main} locale={locale} onLocaleChange={setLocale}>
      <p role="status" className="mb-3 rounded-xl bg-highlight px-4 py-2 text-center text-sm font-semibold">
        Development preview · Illustrative data only · 10–22 Dec 2026 {notice}
      </p>
      {page === 'Home' ? <Home business={demo} navigate={navigate} /> : <MyBusiness business={demo} />}
    </AppLayout>
  )
}
