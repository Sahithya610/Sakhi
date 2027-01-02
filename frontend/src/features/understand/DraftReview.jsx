import { useTranslation } from '../../i18n/language'
import TransactionReviewCard from '../../components/ui/TransactionReviewCard'
import { reviewPolicy, selectedDraft } from './review'

export default function DraftReview({ messages, catalog, session, phase, review, correction, busy }) {
  const t = useTranslation()
  const message = messages.at(-1)
  const draft = selectedDraft(message)
  if (!draft || draft.status !== 'pending') return null
  const { batch } = message
  const products = catalog.products ?? []
  const policy = reviewPolicy(batch, draft, correction, products)
  const act = (kind, values) => session.reviewDraft(kind, draft, products, values)
  const link = 'min-h-12 cursor-pointer rounded-xl px-3 text-sm font-bold text-action underline disabled:cursor-wait'
  const warning = batch.drafts.length === 1 && Boolean(draft.potential_duplicates?.length) && (
    <p role="alert" className="text-sm font-bold text-action">{t("You may have recorded this already. Please check.")}</p>
  )

  if (review?.reserved || policy.separate) {
    return <p role="status">{t(review?.error ?? 'This can’t be recorded here.')}</p>
  }
  return (
    <div className="max-w-2xl space-y-2">
      {policy.edit && !review?.check && (
        <TransactionReviewCard key={message.id + draft.id} draft={draft} products={products}
          policy={policy} retry={Boolean(review?.intent)} confirming={phase === 'confirm'} disabled={busy}
          onConfirm={() => act('confirm')} onUpdate={changes => act('edit', changes)}>
          {warning}
          {policy.inventory?.review_id && !correction?.error && (
            <section className="space-y-2 rounded-2xl bg-support/60 p-4">
              <h3 className="font-bold">{t(policy.inventory.kind === 'opening_stock' ? 'Opening stock' : 'Inventory adjustment')}</h3>
              <p>{t('Recorded {recorded} + unrecorded {increase} = {counted} {unit} before the sale.', policy.inventory)}</p>
              <p className="font-bold">{t('After the sale, {remaining} {unit} will remain.', policy.inventory)}</p>
            </section>
          )}
          {policy.needsProduct && <p role="status" className="text-sm">
            {catalog.products === null ? t('Checking the registered product…') :
              <button className={link} disabled={busy} onClick={catalog.reload}>{t("Check registered product again")}</button>}
          </p>}
          {!policy.confirm && !policy.needsCount && !policy.needsProduct && !correction?.error &&
            <p className="text-sm text-action">{t("Check the date and financial details before recording.")}</p>}
        </TransactionReviewCard>
      )}
      <div className="space-y-1 text-sm sm:ml-10">
        {!policy.edit && warning}
        {(policy.replace || policy.conflicts) && <p>{t("If the details are wrong, choose “Don't record this” and tell me again.")}</p>}
        {review?.error && <p role="alert" className="text-action">{t(review.error)}</p>}
        {['check', 'edit', 'reject'].includes(phase) && <p role="status">{t("Checking the details…")}</p>}
        {review?.check ? (
          <button className={link} disabled={busy} onClick={() => act('check')}>{t("Check again")}</button>
        ) : policy.reject && (
          <button className={link} disabled={busy || correction?.refresh} onClick={() => {
            if (window.confirm(t('Leave this out of your records? You can tell me again later.'))) {
              act('reject')
            }
          }}>{t("Don't record this")}</button>
        )}
      </div>
    </div>
  )
}
