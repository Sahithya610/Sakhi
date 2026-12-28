import { useRef } from 'react'
import { ArrowLeft, ArrowRight, Boxes, HandCoins, List, ReceiptText, ShoppingBag } from 'lucide-react'
import Button from '../../components/ui/Button'
import { activityDetails, activityStatus, proposalLabels } from './activities'
import Clarification from './Clarification'

const accents = ['bg-accent', 'bg-support', 'bg-highlight']
const navButton = 'inline-flex min-h-12 items-center gap-1 rounded-xl px-2 font-bold text-action enabled:cursor-pointer enabled:hover:bg-accent disabled:opacity-40'

export function Proposals({ proposals, onOrder }) {
  if (!proposals.length) return null
  return (
    <aside className="mt-3 rounded-2xl bg-highlight/50 p-3 text-sm">
      <h3 className="font-bold">Requires a separate workflow</h3>
      <ul className="ml-4 list-disc">
        {proposals.map((proposal, index) => (
          <li key={index}>
            {proposalLabels[proposal.intent] ?? 'Separate request'}
            {proposal.unresolved?.map((note, i) => <p key={i}>{note}</p>)}
            {onOrder && proposal.intent === 'order_check' && <button className={navButton}
              onClick={() => onOrder(proposal)}>Review order in Decide <ArrowRight size={16} aria-hidden="true" /></button>}
            {['advance', 'order_acceptance', 'order_reassessment'].includes(proposal.intent) &&
              <p>Open the checked order in Decide. A description alone can’t identify the order.</p>}
          </li>
        ))}
      </ul>
      <p className="mt-1">No action has been taken on these requests.</p>
    </aside>
  )
}

function ActivityRow({ draft, batch, products, issue, position, selected }) {
  const { label, details } = activityDetails(batch, draft, products)
  const status = activityStatus(batch, draft, issue)
  const Icon = draft.fields?.event_type === 'expense' ? ReceiptText
    : batch.original_sales[draft.id] ? ShoppingBag : draft.fields?.amount != null ? HandCoins : Boxes
  return (
    <div className="flex items-start gap-2 py-2 sm:gap-3 sm:py-3">
      <span className={`shrink-0 rounded-full p-2.5 ${accents[position % accents.length]}`}>
        <Icon size={20} aria-hidden="true" />
      </span>
      <div className="min-w-0 flex-1">
        <div className="flex flex-wrap items-center justify-between gap-x-3 gap-y-1">
          <h3 className="font-bold">{label}</h3>
          <span className={`rounded-lg px-2 py-1 text-xs font-bold ${status === 'Needs information' ? 'bg-highlight' : 'bg-canvas'}`}>
            {status}
          </span>
        </div>
        {details && <p className="mt-1 text-sm">{details}</p>}
        {draft.potential_duplicates?.map((note, i) => <p className="text-sm text-action" key={i}>Possible duplicate · {note}</p>)}
        {!selected && draft.contradictions?.map((note, i) => <p className="text-sm text-action" key={i}>{note}</p>)}
      </div>
    </div>
  )
}

export default function ActivityReview({ message, session, issues, busy, cooling, catalog, onOrder }) {
  const { batch, selectedId, question } = message
  const { drafts, proposals } = batch
  const index = drafts.findIndex(item => item.id === selectedId)
  const draft = drafts[index]
  const heading = useRef(null)
  const products = catalog.products ?? []

  function go(id) {
    session.selectActivity(id)
    heading.current.focus({ preventScroll: true })
  }

  return (
    <section aria-label="Activity review" className="max-w-xl space-y-3 [overflow-wrap:anywhere] sm:ml-10">
      <div className="rounded-panel border border-ink/15 bg-white p-3 sm:p-5">
        <h2 ref={heading} tabIndex={-1} aria-live="polite" className="font-heading text-base sm:text-lg font-bold focus-visible:rounded-lg focus-visible:outline-action">
          {draft ? 'Activity ' + (index + 1) + ' of ' + drafts.length : 'Your business activities'}
        </h2>
        {draft ? (
          <>
            <div className="mt-3 flex gap-1" aria-hidden="true">
              {drafts.map(item => <span key={item.id} className={`h-1.5 flex-1 rounded-full ${item.id === selectedId ? 'bg-action' : 'bg-accent'}`} />)}
            </div>
            <ActivityRow draft={draft} batch={batch} products={products} position={index}
              issue={issues?.[selectedId]} selected={Boolean(question)} />
            <nav aria-label="Review activities" className="flex flex-wrap items-center justify-between border-t border-ink/10 text-sm">
              <button className={navButton} disabled={busy || index === 0} onClick={() => go(drafts[index - 1].id)}>
                <ArrowLeft size={16} aria-hidden="true" /> Previous
              </button>
              <button className={navButton} disabled={busy || index === drafts.length - 1} onClick={() => go(drafts[index + 1].id)}>
                Next <ArrowRight size={16} aria-hidden="true" />
              </button>
              <button className={navButton + ' mx-auto w-full justify-center sm:order-first sm:mx-0 sm:w-auto'}
                disabled={busy} onClick={() => go(null)}>
                <List size={16} aria-hidden="true" /> Return to overview
              </button>
            </nav>
          </>
        ) : (
          <>
            <p className="text-sm">{drafts.length} activities</p>
            <ol className="my-2 divide-y divide-ink/10">
              {drafts.map((item, i) => (
                <li key={item.id}><ActivityRow draft={item} batch={batch} position={i}
                  products={products} issue={issues?.[item.id]} /></li>
              ))}
            </ol>
            {drafts.some(item => item.status === 'pending') &&
              <p className="mb-3 text-sm">Pending activities haven’t been recorded yet.</p>}
            <Button className="w-full" onClick={() => go(drafts[0].id)}>
              Review activities <ArrowRight size={18} aria-hidden="true" />
            </Button>
          </>
        )}
        {!draft && <Proposals proposals={proposals} onOrder={!busy && onOrder} />}
      </div>
      {question && (
        <div className="space-y-2">
          <h3 className="font-bold">{question.text}</h3>
          <Clarification catalog={catalog} key={selectedId} question={question} answer={session.answer}
            rememberAnswer={session.rememberAnswer} correction={issues?.[selectedId]} busy={busy} cooling={cooling} />
        </div>
      )}
    </section>
  )
}
