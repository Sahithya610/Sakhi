import { useTranslation } from '../../i18n/language'
import TransactionReviewCard from '../../components/ui/TransactionReviewCard'
import { reviewPolicy, selectedDraft } from './review'

export function Evidence({ draft, original, sale }) {
  const t = useTranslation()
  const entries = Object.entries(original?.provenance ?? draft.provenance ?? {})
  const supplied = Object.entries(sale?.supplied ?? {}).filter(([, value]) => value != null)
  return (
    <details className="text-sm [overflow-wrap:anywhere]">
      <summary className="cursor-pointer font-bold text-action">{t("Original details and evidence")}</summary>
      <ul className="mt-2 space-y-1">
        {draft.extracted_product_name && <li>{t("Product mentioned ·")} {draft.extracted_product_name}</li>}
        {entries.map(([field, source]) => (
          <li key={field}>
            {t(field.replaceAll('_', ' '))} · {t(source.state)}
            {source.evidence && ' · ' + source.evidence}
            {draft.provenance?.[field]?.state === 'confirmed' && t(' · Reviewed')}
          </li>
        ))}
        {supplied.map(([field, value]) => <li key={field}>{t("Original")} {t(field.replaceAll('_', ' '))} · {value}</li>)}
        {sale?.derived_total != null && <li>{t("Original calculated total · ₹")}{sale.derived_total}</li>}
        {draft.ambiguities?.map((note, index) => <li key={index}>{note}</li>)}
      </ul>
    </details>
  )
}

export default function DraftReview({ messages, catalog, session, phase, review, correction, busy }) {
  const t = useTranslation()
  const message = messages.at(-1)
  const draft = selectedDraft(message)
  if (!draft || draft.status !== 'pending') return null
  const { batch } = message
  const products = catalog.products ?? []
  const policy = reviewPolicy(batch, draft, correction, products)
  const original = messages.find(item => item.batch?.utterance_id === batch.utterance_id)
    ?.batch.drafts.find(item => item.id === draft.id)
  const act = (kind, values) => session.reviewDraft(kind, draft, products, values)
  const link = 'min-h-12 cursor-pointer rounded-xl px-3 text-sm font-bold text-action underline disabled:cursor-wait'
  const evidence = <>
    {batch.drafts.length === 1 && draft.potential_duplicates?.map((note, index) => (
      <p key={index} className="text-sm font-bold text-action">{t("Possible duplicate ·")} {note}</p>
    ))}
    <Evidence draft={draft} original={original} sale={batch.original_sales[draft.id]} />
  </>

  if (review?.reserved || policy.separate) {
    return <p role="status">{t(review?.error ?? 'This activity needs a separate workflow. It can’t be recorded here.')}</p>
  }
  return (
    <div className="max-w-2xl space-y-2">
      {policy.edit && !review?.check && (
        <TransactionReviewCard key={message.id + draft.id} draft={draft} products={products}
          policy={policy} retry={Boolean(review?.intent)} confirming={phase === 'confirm'} disabled={busy}
          onConfirm={() => act('confirm')} onUpdate={changes => act('edit', changes)}>
          {evidence}
          {policy.needsProduct && <p role="status" className="text-sm">
            {catalog.products === null ? t('Checking the registered product…') :
              <button className={link} disabled={busy} onClick={catalog.reload}>{t("Check registered product again")}</button>}
          </p>}
          {!policy.confirm && !policy.needsProduct &&
            <p className="text-sm text-action">{t("Check the date and financial details before recording.")}</p>}
        </TransactionReviewCard>
      )}
      <div className="space-y-1 text-sm sm:ml-10">
        {!policy.edit && evidence}
        {(policy.replace || policy.conflicts) && <p>{t("If the original evidence or unit price is wrong, reject this draft and enter a fresh message for this activity only.")}</p>}
        {review?.error && <p role="alert" className="text-action">{t(review.error)}</p>}
        {['check', 'edit', 'reject'].includes(phase) && <p role="status">{t("Checking the draft…")}</p>}
        {review?.check ? (
          <button className={link} disabled={busy} onClick={() => act('check')}>{t("Check latest draft")}</button>
        ) : policy.reject && (
          <button className={link} disabled={busy || correction?.refresh} onClick={() => {
            if (window.confirm(t('Reject this activity? It won’t be recorded. You can describe it again in a new message.'))) {
              act('reject')
            }
          }}>{t("Reject activity")}</button>
        )}
      </div>
    </div>
  )
}
