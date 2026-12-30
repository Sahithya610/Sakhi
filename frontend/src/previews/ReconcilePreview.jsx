import { useEffect, useState } from 'react'
import AppLayout from '../components/layout/AppLayout'
import Reconcile from '../pages/Reconcile'
import { createCheck } from '../features/reconcile/flow'
import { createDemo, example } from './stockDemo'

function Preview({ reset }) {
  const [locale, setLocale] = useState('en-IN')
  const [notice, setNotice] = useState('')
  const [{ check, business }] = useState(() => {
    const { business, api } = createDemo(350)
    return { business, check: createCheck(business, api) }
  })
  useEffect(() => check.clear, [check])
  return <AppLayout page="Reconcile" locale={locale} onLocaleChange={setLocale}
    navigate={() => setNotice('Only Reconcile is available in this preview.')}>
    <div className="mx-auto mb-4 flex max-w-3xl flex-wrap items-center justify-between gap-x-3 rounded-xl bg-highlight px-4 py-2 text-sm">
      <div className="min-w-0 flex-1 basis-52">
        <strong>Development preview · Lakshmi Pickles</strong>
        <p>Illustrative data only. Count 12 jars, then use the sample explanation. Demo activities are from yesterday.</p>
        <p role="status">{notice}</p>
      </div>
      <button className="min-h-12 cursor-pointer font-bold text-action underline" onClick={reset}>Reset preview</button>
    </div>
    <Reconcile business={business} check={check} locale={locale} example={example} />
  </AppLayout>
}

export default function ReconcilePreview() {
  const [version, setVersion] = useState(0)
  return <Preview key={version} reset={() => setVersion(n => n + 1)} />
}
