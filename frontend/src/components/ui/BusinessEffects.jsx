import { Banknote, Clock, PackageMinus, HandCoins } from 'lucide-react'
import { rupees, proposedSale } from '../../utils/transactionReview'

function Tile({ icon: Icon, label, value, color }) {
  return (
    <div className={`rounded-2xl p-3 ${color}`}>
      <div className="flex items-start gap-2 text-sm">
        <Icon size={18} className="shrink-0" aria-hidden="true" />
        {label}
      </div>
      <p className="mt-1 font-heading text-lg font-bold">{value}</p>
    </div>
  )
}

export default function BusinessEffects({ type, details, reveal }) {
  const { amount, paymentStatus, quantity } = details
  const earlier = type === 'payment' && paymentStatus === 'earlier'
  const unpaid = type === 'expense' && paymentStatus === 'unpaid'
  const sale = proposedSale(type, details)
  const advance = type === 'payment' && paymentStatus === 'advance'

  return (
    <section data-reveal={reveal} className="border-t border-ink/10 pt-4">
      <h3>How this affects your business</h3>
      <p className="mt-1 text-sm">Proposed changes only. No records have changed.</p>
      <div className="mt-3 grid gap-2 sm:grid-cols-[repeat(auto-fit,minmax(10rem,1fr))]">
        {type === 'expense' ? (
          <Tile icon={unpaid ? Clock : Banknote} color={unpaid ? 'bg-highlight' : 'bg-accent'}
            label={unpaid ? 'Still payable' : 'Money paid'} value={rupees(amount)} />
        ) : (
          <Tile icon={Banknote} color="bg-support" label={advance ? 'Money received as a customer advance' : 'Money received'} value={rupees(sale ? sale.paid : amount)} />
        )}
        {sale?.due > 0 && <Tile icon={Clock} color="bg-highlight" label="Yet to receive (udhaar)" value={rupees(sale.due)} />}
        {sale && <Tile icon={PackageMinus} color="bg-accent" label="Stock reduction" value={'−' + quantity.toLocaleString('en-IN')} />}
        {earlier && <Tile icon={HandCoins} color="bg-highlight" label="Possible udhaar reduction" value={rupees(amount)} />}
      </div>
      {earlier && <p className="mt-2 text-sm">The udhaar reduction requires backend verification of the earlier sale and balance.</p>}
    </section>
  )
}
