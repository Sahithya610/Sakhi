import { useCallback, useEffect, useState, useSyncExternalStore } from 'react'
import { useTranslation } from '../../i18n/language'
import Button from '../../components/ui/Button'
import { Feedback } from '../business/Snapshot'
import { useRead } from '../business/useRead'
import { readStock } from '../stock/entry'
import { Checks } from '../../pages/Stock'
import Reconcile from '../../pages/Reconcile'

export default function InlineCount({ stock, business, check, locale, finish, onRestart, returnLabel = 'Back to conversation', autoFinish = false }) {
  const t = useTranslation()
  const state = useSyncExternalStore(check.subscribe, check.snapshot, check.snapshot)
  const [opened, setOpened] = useState(false)
  const [fresh, setFresh] = useState(false)
  const load = useCallback(signal => readStock(business, 0, signal), [business])
  const request = useRead(load)
  const { data: report, retry } = request
  const restart = useCallback(() => {
    onRestart?.()
    setOpened(false)
    setFresh(true)
    retry()
  }, [retry, onRestart])
  const completed = opened && state.step === 4
  useEffect(() => {
    if (autoFinish && completed && !state.busy) finish(true)
  }, [autoFinish, completed, finish, state.busy])
  const changed = report && stock.version != null && report.total !== stock.version
  return <section className="grid min-w-0 gap-3">
    {opened && state.review ?
      <Reconcile check={check} business={business} locale={locale} onCancel={restart} />
      : !report || request.loading || request.failed ?
        <Feedback request={request} label="recorded stock" />
        : report.product_id !== stock.product_id || report.unit !== stock.unit ?
          <p role="alert">{t('Check registered product again')}</p>
          : <fieldset disabled={Boolean(state.busy)} className="min-w-0">
            {report.pending.length > 0 && <p>{t('Review the earlier count before starting a new one.')}</p>}
            {!report.pending.length && changed && <p role="status">{t('Stock changed. Please count again.')}</p>}
            <Checks report={report} check={check} locale={locale} reload={retry}
              countRequest={fresh || changed ? null : { productId: stock.product_id, quantity: stock.quantity }}
              onReview={() => { if (check.snapshot().review) setOpened(true); else restart() }} />
          </fieldset>}
    <Button variant="secondary" disabled={Boolean(state.busy)} onClick={() => finish(completed)}>
      {t(returnLabel)}
    </Button>
  </section>
}
