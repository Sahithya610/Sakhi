import { memo } from 'react'
import { motion, useReducedMotion } from 'motion/react'
import { proposedSale, rupees } from '../../utils/transactionReview'

function summaryFor({ type, details }) {
  const { paymentStatus, amount, customer, description, product, quantity, saleTotal } = details
  const sale = proposedSale(type, details)
  if (sale) {
    return {
      title: 'Sale confirmed!',
      rows: [
        ['Product', product], ['Quantity sold', quantity.toLocaleString('en-IN')],
        ['Total sale amount', rupees(saleTotal ?? amount)], ['Money received', rupees(sale.paid)],
        ['Pending payment', rupees(sale.due)],
      ],
    }
  }
  if (type === 'expense') {
    return {
      title: 'Expense confirmed!',
      rows: [['Expense', description], ['Expense amount', rupees(amount)],
        ['Payment status', paymentStatus === 'paid' ? 'Paid' : 'Unpaid']],
    }
  }
  const advance = paymentStatus === 'advance'
  const rows = [['Customer', customer], ['Payment description', description],
    [advance ? 'Advance amount' : 'Money received', rupees(amount)]]
  if (!advance) rows.push(['Proposed udhaar reduction (subject to backend verification)', rupees(amount)])
  return { title: advance ? 'Advance confirmed!' : 'Repayment confirmed!', rows }
}

function TransactionConfirmationCard({ snapshot }) {
  const reduced = useReducedMotion()
  const { title, rows } = summaryFor(snapshot)

  return (
    <article className="demo-card max-w-2xl rounded-panel border border-ink/15 bg-white p-4 text-ink [overflow-wrap:anywhere] sm:ml-10 sm:p-6">
      <div className="flex items-center gap-3">
        <motion.span
          aria-hidden="true"
          className="grid size-12 shrink-0 place-items-center rounded-full bg-support"
          initial={reduced ? false : { scale: 0.65 }}
          animate={{ scale: reduced ? 1 : [0.65, 1.045, 1] }}
          transition={{ duration: reduced ? 0 : 0.62, times: [0, 0.4, 1] }}
        >
          <svg width="26" height="26" viewBox="0 0 24 24" fill="none">
            <motion.path
              d="M4 12.5 9.5 18 20 6"
              stroke="currentColor" strokeWidth="2.5" strokeLinecap="round" strokeLinejoin="round"
              initial={reduced ? false : { pathLength: 0 }}
              animate={{ pathLength: 1 }}
              transition={{ duration: reduced ? 0 : 0.45, delay: reduced ? 0 : 0.12 }}
            />
          </svg>
        </motion.span>
        <div>
          <h2 className="text-lg">{title}</h2>
          <p className="text-sm font-medium">Demo transaction</p>
        </div>
      </div>
      <div className="demo-summary mt-4">
        <dl className="grid gap-3 text-sm sm:grid-cols-2 lg:grid-cols-3">
          {rows.map(([label, value]) => (
            <div key={label}><dt>{label}</dt><dd className="font-bold">{value}</dd></div>
          ))}
        </dl>
        <p className="mt-4 border-t border-ink/10 pt-3 text-sm">
          Recorded for this demo session only. No permanent business records have changed.
        </p>
      </div>
    </article>
  )
}

export default memo(TransactionConfirmationCard)
